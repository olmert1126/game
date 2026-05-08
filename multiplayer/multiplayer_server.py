"""
Мультиплеерный сервер для игры на Python/Arcade
Запускается на VPS, хранит состояние игры и рассылает обновления клиентам
"""

import asyncio
import json
import time
import logging
from dataclasses import dataclass, asdict, field
from typing import Dict, List, Optional, Set

# ✅ Правильный импорт для websockets >= 14.0
from websockets.asyncio.server import serve, ServerConnection
from websockets.exceptions import ConnectionClosed

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

# Константы игры
TICK_RATE = 60  # обновлений в секунду
GRAVITY = 0.5
PLAYER_SPEED = 5
JUMP_SPEED = 25
WORLD_BOUNDS = 2000  # границы мира для удаления снарядов


@dataclass
class PlayerState:
    """Состояние игрока для передачи по сети"""
    player_id: int
    x: float = 100.0
    y: float = 100.0
    change_x: float = 0.0
    change_y: float = 0.0
    hp: int = 400
    max_hp: int = 400
    is_alive: bool = True
    facing: str = "right"
    is_attacking: bool = False
    weapon_type: Optional[str] = None
    last_attack_tick: int = 0  # для кулдауна атаки

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> 'PlayerState':
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class GameState:
    """Полное состояние игры"""
    players: Dict[int, dict]
    projectiles: List[dict]
    level: int
    timestamp: float

    def to_json(self) -> str:
        return json.dumps({
            'players': self.players,
            'projectiles': self.projectiles,
            'level': self.level,
            'timestamp': self.timestamp
        }, separators=(',', ':'))  # компактный JSON для сети


class GameServer:
    """Авторитетный игровой сервер"""

    def __init__(self, host: str = '0.0.0.0', port: int = 8765):
        self.host = host
        self.port = port
        self.clients: Dict[int, ServerConnection] = {}
        self.player_states: Dict[int, PlayerState] = {}
        self.projectiles: List[dict] = []
        self.current_level = 1
        self.tick_count = 0
        self.running = True

        # Карты для коллизий (упрощённо)
        self.walls: List[tuple] = []  # [(x, y, width, height), ...]

        logger.info(f"🎮 Сервер инициализирован на {host}:{port}")
        logger.info(f"📡 Tick rate: {TICK_RATE} Гц")

    async def register(self, websocket: ServerConnection, player_id: int) -> bool:
        """Регистрация игрока"""
        if player_id in self.clients:
            logger.warning(f"⚠️ Игрок {player_id} уже подключён")
            return False

        self.clients[player_id] = websocket
        logger.info(f"✅ Игрок {player_id} подключился (всего: {len(self.clients)})")

        # Создаём начальное состояние игрока
        spawn_positions = [(100, 100), (200, 100), (300, 100), (400, 100)]
        spawn = spawn_positions[(player_id - 1) % len(spawn_positions)]

        self.player_states[player_id] = PlayerState(
            player_id=player_id,
            x=spawn[0],
            y=spawn[1],
            change_x=0,
            change_y=0,
            hp=400,
            max_hp=400,
            is_alive=True,
            facing="right",
            is_attacking=False
        )

        await self.broadcast_state()
        return True

    async def unregister(self, player_id: int):
        """Отключение игрока"""
        if player_id in self.clients:
            del self.clients[player_id]
        if player_id in self.player_states:
            del self.player_states[player_id]
        logger.info(f"❌ Игрок {player_id} отключился (осталось: {len(self.clients)})")
        await self.broadcast_state()

    async def handle_input(self, player_id: int, input_data: dict):
        """Обработка ввода от клиента"""
        state = self.player_states.get(player_id)
        if not state or not state.is_alive:
            return

        # Применяем ввод
        if input_data.get('jump') and state.change_y == 0:
            state.change_y = JUMP_SPEED

        if input_data.get('left'):
            state.change_x = -PLAYER_SPEED
            state.facing = "left"
        elif input_data.get('right'):
            state.change_x = PLAYER_SPEED
            state.facing = "right"
        else:
            state.change_x = 0

        # Атака с кулдауном (минимум 10 тиков между атаками)
        if input_data.get('attack') and self.tick_count - state.last_attack_tick > 10:
            state.is_attacking = True
            state.last_attack_tick = self.tick_count

            # Создаём снаряд для волшебника (игрок 2)
            if player_id == 2:
                direction = 1 if state.facing == "right" else -1
                projectile_x = state.x + (30 * direction)
                self.projectiles.append({
                    'id': f"{player_id}_{self.tick_count}",
                    'x': projectile_x,
                    'y': state.y,
                    'start_x': projectile_x,  # ✅ Добавлено для отслеживания дистанции
                    'direction': state.facing,
                    'damage': 40,
                    'owner_id': player_id,
                    'created_tick': self.tick_count
                })

    def update_physics(self):
        """Обновление физики (серверная авторитетная логика)"""
        for player_id, state in self.player_states.items():
            if not state.is_alive:
                continue

            # Гравитация
            state.change_y -= GRAVITY

            # Движение
            state.x += state.change_x
            state.y += state.change_y

            # Простейшая коллизия с "полом"
            if state.y < 0:
                state.y = 0
                state.change_y = 0

            # Ограничение мира (опционально)
            state.x = max(0, min(state.x, WORLD_BOUNDS))

            # Сброс атаки после одного тика
            if state.is_attacking:
                state.is_attacking = False

        # Обновление снарядов
        for proj in self.projectiles[:]:
            speed = 50
            direction = 1 if proj['direction'] == "right" else -1
            proj['x'] += speed * direction

            # Удаление снарядов за пределами или старых
            travel_distance = abs(proj['x'] - proj.get('start_x', proj['x']))
            age = self.tick_count - proj.get('created_tick', self.tick_count)

            if travel_distance > WORLD_BOUNDS or age > 120:  # 2 секунды жизни
                self.projectiles.remove(proj)

    async def broadcast_state(self):
        """Отправка состояния всем клиентам"""
        if not self.clients:
            return

        game_state = GameState(
            players={pid: state.to_dict() for pid, state in self.player_states.items()},
            projectiles=self.projectiles.copy(),
            level=self.current_level,
            timestamp=time.time()
        )

        message = game_state.to_json()
        disconnected: List[int] = []

        for player_id, websocket in self.clients.items():
            try:
                await websocket.send(message)
            except ConnectionClosed:
                disconnected.append(player_id)
            except Exception as e:
                logger.error(f"Ошибка отправки игроку {player_id}: {e}")
                disconnected.append(player_id)

        # Обрабатываем отключения
        for player_id in disconnected:
            await self.unregister(player_id)

    async def game_loop(self):
        """Основной игровой цикл"""
        logger.info("🔄 Запуск игрового цикла")

        while self.running:
            tick_start = time.perf_counter()

            # Обновляем физику
            self.update_physics()
            self.tick_count += 1

            # Рассылаем состояние
            await self.broadcast_state()

            # Поддержание tick rate
            elapsed = time.perf_counter() - tick_start
            tick_duration = 1.0 / TICK_RATE

            if elapsed < tick_duration:
                await asyncio.sleep(tick_duration - elapsed)
            else:
                # Предупреждение если тик занимает слишком много времени
                if elapsed > tick_duration * 2:
                    logger.warning(f"⚠️ Тик {self.tick_count} занял {elapsed*1000:.1f}мс (ожидалось {tick_duration*1000:.1f}мс)")

    async def handler(self, websocket: ServerConnection):
        """✅ Правильная сигнатура обработчика для websockets >= 10.0"""
        player_id: Optional[int] = None

        try:
            # Первое сообщение - регистрация с ID
            init_msg = await websocket.recv()
            data = json.loads(init_msg)
            player_id = data.get('player_id')

            if not player_id:
                # Авто-назначение ID если не указан
                existing_ids = set(self.clients.keys())
                player_id = 1
                while player_id in existing_ids:
                    player_id += 1

            if not await self.register(websocket, player_id):
                await websocket.close(4000, "Player ID already taken")
                return

            # Обработка входящих сообщений
            async for message in websocket:
                try:
                    data = json.loads(message)
                    msg_type = data.get('type')

                    if msg_type == 'input':
                        await self.handle_input(player_id, data.get('input', {}))
                    elif msg_type == 'disconnect':
                        break
                    elif msg_type == 'ping':
                        # Ответ на пинг для проверки соединения
                        await websocket.send(json.dumps({'type': 'pong', 'timestamp': time.time()}))

                except json.JSONDecodeError as e:
                    logger.warning(f"⚠️ Неверный JSON от игрока {player_id}: {e}")
                except Exception as e:
                    logger.error(f"❌ Ошибка обработки сообщения от {player_id}: {e}")

        except ConnectionClosed as e:
            logger.info(f"🔌 Соединение закрыто для игрока {player_id}: {e.code} {e.reason}")
        except Exception as e:
            logger.error(f"❌ Критическая ошибка в обработчике: {e}", exc_info=True)
        finally:
            if player_id:
                await self.unregister(player_id)

    async def run(self):
        """Запуск сервера"""
        logger.info(f"🚀 Запуск сервера на {self.host}:{self.port}")

        try:
            async with serve(self.handler, self.host, self.port) as server:
                logger.info("✅ Сервер WebSocket запущен")
                # Запускаем игровой цикл параллельно
                game_task = asyncio.create_task(self.game_loop())

                # Ждём завершения сервера (при получении сигнала)
                await server.wait_closed()
                self.running = False
                await game_task

        except OSError as e:
            logger.error(f"❌ Не удалось запустить сервер: {e}")
            raise
        except KeyboardInterrupt:
            logger.info("🛑 Получен сигнал остановки")
        finally:
            self.running = False
            logger.info("🔚 Сервер остановлен")


async def main():
    server = GameServer(host='0.0.0.0', port=8765)
    await server.run()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Сервер остановлен пользователем")
    except Exception as e:
        logger.error(f"💥 Критическая ошибка: {e}", exc_info=True)