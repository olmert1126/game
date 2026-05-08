import asyncio
import json
import websockets
import logging
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, asdict
import time

# Настройки
SERVER_HOST = "0.0.0.0"
SERVER_PORT = 8765
TICK_RATE = 60
GRAVITY = 0.5
PLAYER_SPEED = 5
JUMP_FORCE = 25

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("Server")


@dataclass
class PlayerState:
    id: str
    x: float
    y: float
    vx: float
    vy: float
    facing: str = "right"
    is_attacking: bool = False
    hp: float = 100.0
    max_hp: float = 100.0
    character_type: str = "hero"
    on_ground: bool = False


@dataclass
class MonsterState:
    id: str
    type: str
    x: float
    y: float
    vx: float
    vy: float
    hp: float
    max_hp: float
    is_alive: bool = True


@dataclass
class ProjectileState:
    id: str
    owner_id: str
    x: float
    y: float
    vx: float
    vy: float
    damage: int
    active: bool = True


class GameServer:
    def __init__(self):
        self.players: Dict[str, PlayerState] = {}
        self.monsters: List[MonsterState] = []
        self.projectiles: List[ProjectileState] = []
        self.next_monster_id = 0
        self.next_proj_id = 0
        self.running = True
        self.last_tick_time = time.time()

    def add_player(self, player_id: str, char_type: str) -> PlayerState:
        # Спавн в случайной точке или (0,0) для примера
        p = PlayerState(
            id=player_id,
            x=100 + len(self.players) * 50,
            y=300,
            vx=0, vy=0,
            character_type=char_type
        )
        self.players[player_id] = p
        logger.info(f"Player {player_id} ({char_type}) joined. Total: {len(self.players)}")
        return p

    def remove_player(self, player_id: str):
        if player_id in self.players:
            del self.players[player_id]
            logger.info(f"Player {player_id} disconnected.")

    def spawn_monster(self, x, y, m_type="slime", hp=50):
        m = MonsterState(
            id=f"m_{self.next_monster_id}",
            type=m_type,
            x=x, y=y,
            vx=0, vy=0,
            hp=hp, max_hp=hp,
            is_alive=True
        )
        self.next_monster_id += 1
        self.monsters.append(m)
        return m

    def update_physics(self):
        # 1. Обновление игроков
        for p in list(self.players.values()):
            # Гравитация
            p.vy -= GRAVITY
            p.x += p.vx
            p.y += p.vy

            # Простая коллизия с "полом" (y=0)
            if p.y < 0:
                p.y = 0
                p.vy = 0
                p.on_ground = True
            else:
                p.on_ground = False

            # Трение
            p.vx *= 0.9

        # 2. Обновление снарядов
        for proj in self.projectiles:
            if not proj.active: continue
            proj.x += proj.vx
            proj.y += proj.vy

            # Удаление если улетел далеко
            if abs(proj.x) > 10000 or abs(proj.y) > 10000 or proj.y < -500:
                proj.active = False

        # Очистка неактивных снарядов
        self.projectiles = [p for p in self.projectiles if p.active]

        # 3. Обновление монстров (простейший AI - падение)
        for m in self.monsters:
            if not m.is_alive: continue
            m.vy -= GRAVITY
            m.y += m.vy
            if m.y < 0:
                m.y = 0
                m.vy = 0

        # 4. Коллизии (Упрощенно: снаряды vs монстры/игроки)
        # Здесь можно добавить сложную логику хитбоксов

    def get_state_snapshot(self) -> dict:
        return {
            "type": "state_update",
            "players": [asdict(p) for p in self.players.values()],
            "monsters": [asdict(m) for m in self.monsters if m.is_alive],
            "projectiles": [asdict(p) for p in self.projectiles if p.active],
            "time": time.time()
        }

    async def handle_client(self, websocket):
        player_id = None
        try:
            # Ждем первое сообщение с типом персонажа
            init_msg = await websocket.recv()
            data = json.loads(init_msg)

            if data.get("type") == "join":
                player_id = data.get("id", str(id(websocket)))
                char_type = data.get("character", "hero")
                self.add_player(player_id, char_type)

                # Отправляем текущее состояние мира новому игроку
                await websocket.send(json.dumps(self.get_state_snapshot()))

                async for message in websocket:
                    try:
                        data = json.loads(message)
                        if data.get("type") == "input" and player_id in self.players:
                            p = self.players[player_id]
                            inp = data.get("input", {})

                            # Обработка ввода
                            if inp.get("left"):
                                p.vx = -PLAYER_SPEED
                            elif inp.get("right"):
                                p.vx = PLAYER_SPEED
                            else:
                                p.vx = 0

                            if inp.get("jump") and p.on_ground:
                                p.vy = JUMP_FORCE

                            if inp.get("attack"):
                                p.is_attacking = True
                                # Логика создания снаряда для мага
                                if p.character_type == "wizard":
                                    direction = 1 if p.facing == "right" else -1
                                    self.projectiles.append(ProjectileState(
                                        id=f"p_{self.next_proj_id}",
                                        owner_id=player_id,
                                        x=p.x, y=p.y + 20,
                                        vx=10 * direction, vy=0,
                                        damage=20
                                    ))
                                    self.next_proj_id += 1
                            else:
                                p.is_attacking = False

                            if inp.get("facing"):
                                p.facing = inp["facing"]

                    except json.JSONDecodeError:
                        continue
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            if player_id:
                self.remove_player(player_id)

    async def game_loop(self):
        while self.running:
            start = time.time()
            self.update_physics()

            # Рассылка состояния всем подключенным
            if self.players:
                state_data = json.dumps(self.get_state_snapshot())
                # В реальной реализации лучше использовать websockets.broadcast
                await asyncio.gather(
                    *[p.send(state_data) for p in list(self.players.keys())],
                    return_exceptions=True
                )

            elapsed = time.time() - start
            sleep_time = max(0, (1.0 / TICK_RATE) - elapsed)
            await asyncio.sleep(sleep_time)

    async def run(self):
        logger.info(f"🎮 Сервер запущен на {SERVER_HOST}:{SERVER_PORT}")
        logger.info(f"📊 Tick rate: {TICK_RATE}, Физика: g={GRAVITY}, speed={PLAYER_SPEED}")

        # Запускаем игровой цикл и сервер параллельно
        game_task = asyncio.create_task(self.game_loop())

        async with websockets.serve(self.handle_client, SERVER_HOST, SERVER_PORT):
            await game_task


async def main():
    server = GameServer()
    try:
        await server.run()
    except KeyboardInterrupt:
        logger.info("Сервер остановлен пользователем.")
        server.running = False
    except Exception as e:
        logger.error(f"Критическая ошибка: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(main())