# Сервер мультиплеера для аркадной игры
# Обрабатывает только: координаты игроков, монстров, удары и физику

import asyncio
import json
import websockets
import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Set
import math

# === КОНФИГУРАЦИЯ (должна совпадать с game_view.py) ===
SERVER_HOST = '0.0.0.0'
SERVER_PORT = 8765
TICK_RATE = 60
GRAVITY = 0.5
PLAYER_SPEED = 5
JUMP_SPEED = 25
WORLD_BOUNDS = 10000

# Типы сообщений
MSG_REGISTER = 'register'
MSG_INPUT = 'input'
MSG_STATE = 'state'
MSG_ERROR = 'error'
MSG_PING = 'ping'
MSG_PONG = 'pong'
MSG_ATTACK = 'attack'
MSG_DAMAGE = 'damage'


@dataclass
class Vector2:
    x: float = 0.0
    y: float = 0.0


@dataclass
class PlayerData:
    id: int
    player_id: str  # Уникальный ID подключения
    x: float = 100.0
    y: float = 400.0
    change_x: float = 0.0
    change_y: float = 0.0
    hp: float = 400.0
    max_hp: float = 400.0
    is_alive: bool = True
    facing: str = "right"
    is_attacking: bool = False
    attack_frame: int = 0
    character_type: str = "death_knight"  # или "wizard"
    number_player: int = 1

    def to_dict(self):
        return {
            'id': self.id,
            'x': self.x,
            'y': self.y,
            'change_x': self.change_x,
            'change_y': self.change_y,
            'hp': self.hp,
            'max_hp': self.max_hp,
            'is_alive': self.is_alive,
            'facing': self.facing,
            'is_attacking': self.is_attacking,
            'attack_frame': self.attack_frame,
            'character_type': self.character_type,
            'number_player': self.number_player
        }


@dataclass
class MonsterData:
    id: int
    x: float = 500.0
    y: float = 400.0
    change_x: float = 0.0
    change_y: float = 0.0
    hp: float = 100.0
    max_hp: float = 100.0
    is_alive: bool = True
    facing: str = "right"
    is_attacking: bool = False
    monster_type: str = "skeleton"
    attack_cooldown: float = 0.0

    def to_dict(self):
        return {
            'id': self.id,
            'x': self.x,
            'y': self.y,
            'hp': self.hp,
            'max_hp': self.max_hp,
            'is_alive': self.is_alive,
            'facing': self.facing,
            'monster_type': self.monster_type
        }


@dataclass
class ProjectileData:
    id: int
    x: float = 0.0
    y: float = 0.0
    change_x: float = 0.0
    change_y: float = 0.0
    damage: float = 40.0
    direction: str = "right"
    owner_id: int = 0  # ID игрока или монстра
    projectile_type: str = "arrow"  # или "magic"

    def to_dict(self):
        return {
            'id': self.id,
            'x': self.x,
            'y': self.y,
            'change_x': self.change_x,
            'change_y': self.change_y,
            'damage': self.damage,
            'direction': self.direction,
            'owner_id': self.owner_id,
            'projectile_type': self.projectile_type
        }


@dataclass
class HitBox:
    x: float = 0.0
    y: float = 0.0
    width: float = 40.0
    height: float = 60.0
    owner_id: int = 0
    damage: float = 40.0

    def to_dict(self):
        return {
            'x': self.x,
            'y': self.y,
            'width': self.width,
            'height': self.height,
            'owner_id': self.owner_id,
            'damage': self.damage
        }


class PhysicsEngine:
    """Серверная физика для платформы"""

    def __init__(self):
        self.gravity = GRAVITY
        # Простые платформы для примера
        self.platforms = [
            {'x': 0, 'y': 0, 'width': 2000, 'height': 50},      # Земля
            {'x': 300, 'y': 150, 'width': 200, 'height': 20},   # Платформа 1
            {'x': 600, 'y': 250, 'width': 200, 'height': 20},   # Платформа 2
            {'x': 900, 'y': 350, 'width': 200, 'height': 20},   # Платформа 3
        ]

    def check_collision(self, entity, delta_time: float) -> tuple:
        """Проверяет коллизии и возвращает новые координаты"""
        new_x = entity.x + entity.change_x
        new_y = entity.y + entity.change_y

        # Границы мира
        new_x = max(0, min(new_x, WORLD_BOUNDS))

        # Применяем гравитацию
        if not self.on_ground(entity, delta_time):
            entity.change_y -= self.gravity

        new_y = entity.y + entity.change_y

        # Коллизия с платформами
        for platform in self.platforms:
            if self.rect_collision(new_x, new_y, entity, platform):
                # Столкновение сверху
                if entity.change_y < 0 and entity.y >= platform['y'] + platform['height']:
                    new_y = platform['y'] + platform['height']
                    entity.change_y = 0
                # Столкновение снизу
                elif entity.change_y > 0 and entity.y <= platform['y']:
                    new_y = platform['y'] - 1
                    entity.change_y = 0
                # Столкновение сбоку
                elif entity.change_x != 0:
                    new_x = entity.x
                    entity.change_x = 0

        # Пол (минимальная высота)
        if new_y < 0:
            new_y = 0
            entity.change_y = 0

        return new_x, new_y

    def on_ground(self, entity, delta_time: float) -> bool:
        """Проверяет, стоит ли объект на земле"""
        test_y = entity.y - 1
        for platform in self.platforms:
            if (entity.x > platform['x'] and
                entity.x < platform['x'] + platform['width'] and
                test_y <= platform['y'] + platform['height'] and
                entity.y >= platform['y'] + platform['height']):
                return True
        return entity.y <= 50  # Земля

    def rect_collision(self, x, y, entity, platform) -> bool:
        """Простая прямоугольная коллизия"""
        entity_width = 40
        entity_height = 60

        return (x + entity_width/2 > platform['x'] and
                x - entity_width/2 < platform['x'] + platform['width'] and
                y + entity_height/2 > platform['y'] and
                y - entity_height/2 < platform['y'] + platform['height'])


class GameServer:
    """Основной игровой сервер"""

    def __init__(self):
        self.players: Dict[str, PlayerData] = {}  # player_id -> PlayerData
        self.monsters: Dict[int, MonsterData] = {}
        self.projectiles: Dict[int, ProjectileData] = {}
        self.active_hits: List[HitBox] = []

        self.next_player_id = 1
        self.next_monster_id = 1
        self.next_projectile_id = 1

        self.physics = PhysicsEngine()

        self.clients: Dict[str, websockets.WebSocketServerProtocol] = {}

        # Инициализация монстров
        self._spawn_monsters()

    def _spawn_monsters(self):
        """Спавнит начальных монстров"""
        monster_positions = [
            (500, 400),
            (800, 400),
            (1200, 400),
        ]
        for x, y in monster_positions:
            self.monsters[self.next_monster_id] = MonsterData(
                id=self.next_monster_id,
                x=x,
                y=y
            )
            self.next_monster_id += 1

    def register_player(self, player_id: str, character_type: str) -> PlayerData:
        """Регистрирует нового игрока"""
        player = PlayerData(
            id=self.next_player_id,
            player_id=player_id,
            x=100 + (self.next_player_id * 50),
            y=400,
            character_type=character_type,
            number_player=self.next_player_id,
            hp=400 if character_type == "death_knight" else 250,
            max_hp=400 if character_type == "death_knight" else 250
        )
        self.players[player_id] = player
        self.next_player_id += 1
        return player

    def handle_input(self, player_id: str, input_data: dict):
        """Обрабатывает ввод от игрока"""
        if player_id not in self.players:
            return

        player = self.players[player_id]

        # Обработка движения
        if 'left' in input_data and input_data['left']:
            player.change_x = -PLAYER_SPEED
            player.facing = "left"
        elif 'right' in input_data and input_data['right']:
            player.change_x = PLAYER_SPEED
            player.facing = "right"
        else:
            player.change_x = 0

        # Прыжок
        if 'jump' in input_data and input_data['jump']:
            if self.physics.on_ground(player, 1/TICK_RATE):
                player.change_y = JUMP_SPEED

        # Атака
        if 'attack' in input_data and input_data['attack']:
            if not player.is_attacking:
                player.is_attacking = True
                player.attack_frame = 0

                # Создаём хитбокс атаки
                hit_x = player.x + (30 if player.facing == "right" else -30)
                self.active_hits.append(HitBox(
                    x=hit_x,
                    y=player.y,
                    width=40,
                    height=60,
                    owner_id=player.id,
                    damage=40
                ))

                # Если волшебник - создаём снаряд
                if player.character_type == "wizard":
                    self.projectiles[self.next_projectile_id] = ProjectileData(
                        id=self.next_projectile_id,
                        x=hit_x,
                        y=player.y,
                        change_x=10 if player.facing == "right" else -10,
                        damage=40,
                        direction=player.facing,
                        owner_id=player.id,
                        projectile_type="magic"
                    )
                    self.next_projectile_id += 1

    def update_monsters(self, delta_time: float):
        """Обновляет логику монстров"""
        for monster in self.monsters.values():
            if not monster.is_alive:
                continue

            # Поиск ближайшего игрока
            target = None
            min_dist = float('inf')

            for player in self.players.values():
                if not player.is_alive:
                    continue
                dist = math.sqrt((player.x - monster.x)**2 + (player.y - monster.y)**2)
                if dist < min_dist and dist < 400:  # Радиус аггро
                    min_dist = dist
                    target = player

            if target:
                # Атака стрелой
                monster.attack_cooldown -= delta_time
                if monster.attack_cooldown <= 0:
                    self.projectiles[self.next_projectile_id] = ProjectileData(
                        id=self.next_projectile_id,
                        x=monster.x,
                        y=monster.y + 10,
                        change_x=(2 if target.x > monster.x else -2) * 4,
                        change_y=((target.y - monster.y) / max(min_dist, 1)) * 4,
                        damage=30,
                        direction="right" if target.x > monster.x else "left",
                        owner_id=monster.id,
                        projectile_type="arrow"
                    )
                    self.next_projectile_id += 1
                    monster.attack_cooldown = 2.0

                monster.facing = "right" if target.x > monster.x else "left"
            else:
                # Патрулирование
                monster.change_x = 2 if monster.facing == "right" else -2

            # Физика монстра
            new_x, new_y = self.physics.check_collision(monster, delta_time)
            monster.x = new_x
            monster.y = new_y

            # Проверка границ патрулирования
            if monster.change_x != 0:
                half_width = 20
                future_left = new_x - half_width
                future_right = new_x + half_width

                blocked = False
                for platform in self.physics.platforms:
                    if (future_left < platform['x'] + platform['width'] and
                        future_right > platform['x'] and
                        monster.y < platform['y'] + platform['height']):
                        blocked = True
                        break

                if blocked:
                    monster.facing = "left" if monster.facing == "right" else "right"

    def update_physics(self, delta_time: float):
        """Обновляет всю физику"""
        # Обновление игроков
        for player in self.players.values():
            if not player.is_alive:
                continue

            new_x, new_y = self.physics.check_collision(player, delta_time)
            player.x = new_x
            player.y = new_y

            # Обновление кадра атаки
            if player.is_attacking:
                player.attack_frame += 1
                if player.attack_frame > 3:
                    player.is_attacking = False
                    player.attack_frame = 0

        # Обновление снарядов
        for proj_id, projectile in list(self.projectiles.items()):
            projectile.x += projectile.change_x
            projectile.y += projectile.change_y

            # Удаление снаряда если улетел далеко
            if abs(projectile.x) > WORLD_BOUNDS or abs(projectile.y) > WORLD_BOUNDS:
                del self.projectiles[proj_id]
                continue

            # Коллизия снаряда с платформами
            for platform in self.physics.platforms:
                if (projectile.x > platform['x'] and
                    projectile.x < platform['x'] + platform['width'] and
                    projectile.y > platform['y'] and
                    projectile.y < platform['y'] + platform['height']):
                    del self.projectiles[proj_id]
                    break

        # Обновление хитбоксов атак
        self.active_hits.clear()

        # Проверка попаданий снарядов
        self._check_projectile_hits()

    def _check_projectile_hits(self):
        """Проверяет попадания снарядов"""
        for proj_id, projectile in list(self.projectiles.items()):
            # Попадание в игроков
            for player_id, player in self.players.items():
                if not player.is_alive:
                    continue
                if projectile.owner_id == player.id:
                    continue  # Не попадать в себя

                dist = math.sqrt((player.x - projectile.x)**2 + (player.y - projectile.y)**2)
                if dist < 30:  # Радиус попадания
                    player.hp -= projectile.damage
                    if player.hp <= 0:
                        player.is_alive = False
                    del self.projectiles[proj_id]
                    break

            # Попадание в монстров
            for monster_id, monster in self.monsters.items():
                if not monster.is_alive:
                    continue
                if projectile.owner_id == monster.id:
                    continue

                dist = math.sqrt((monster.x - projectile.x)**2 + (monster.y - projectile.y)**2)
                if dist < 30:
                    monster.hp -= projectile.damage
                    if monster.hp <= 0:
                        monster.is_alive = False
                    if proj_id in self.projectiles:
                        del self.projectiles[proj_id]
                    break

    def get_game_state(self) -> dict:
        """Возвращает текущее состояние игры"""
        return {
            'players': {pid: p.to_dict() for pid, p in self.players.items()},
            'monsters': {mid: m.to_dict() for mid, m in self.monsters.items()},
            'projectiles': {pid: p.to_dict() for pid, p in self.projectiles.items()},
            'hits': [h.to_dict() for h in self.active_hits]
        }

    async def broadcast_state(self):
        """Рассылает состояние всем клиентам"""
        state = self.get_game_state()
        message = json.dumps({
            'type': MSG_STATE,
            'data': state
        })

        disconnected = []
        for player_id, ws in self.clients.items():
            try:
                await ws.send(message)
            except:
                disconnected.append(player_id)

        # Удаляем отключившихся
        for player_id in disconnected:
            if player_id in self.clients:
                del self.clients[player_id]
            if player_id in self.players:
                del self.players[player_id]

    async def handle_client(self, websocket: websockets.WebSocketServerProtocol):
        """Обрабатывает подключение клиента"""
        player_id = None

        try:
            async for message in websocket:
                try:
                    data = json.loads(message)
                    msg_type = data.get('type')

                    if msg_type == MSG_REGISTER:
                        character_type = data.get('character', 'death_knight')
                        player_id = f"player_{len(self.clients) + 1}"
                        player = self.register_player(player_id, character_type)
                        self.clients[player_id] = websocket

                        # Отправляем подтверждение регистрации
                        await websocket.send(json.dumps({
                            'type': 'registered',
                            'player_id': player_id,
                            'player_data': player.to_dict()
                        }))

                    elif msg_type == MSG_INPUT:
                        if player_id:
                            self.handle_input(player_id, data.get('input', {}))

                    elif msg_type == MSG_PING:
                        await websocket.send(json.dumps({'type': MSG_PONG}))

                except json.JSONDecodeError:
                    await websocket.send(json.dumps({
                        'type': MSG_ERROR,
                        'message': 'Invalid JSON'
                    }))

        finally:
            if player_id and player_id in self.clients:
                del self.clients[player_id]
            if player_id and player_id in self.players:
                del self.players[player_id]

    async def game_loop(self):
        """Игровой цикл сервера"""
        delta_time = 1.0 / TICK_RATE

        while True:
            start_time = time.time()

            # Обновление монстров
            self.update_monsters(delta_time)

            # Обновление физики
            self.update_physics(delta_time)

            # Рассылка состояния
            await self.broadcast_state()

            # Поддержание tick rate
            elapsed = time.time() - start_time
            sleep_time = max(0, delta_time - elapsed)
            await asyncio.sleep(sleep_time)

    async def run(self):
        """Запуск сервера"""
        print(f"🎮 Сервер запущен на {SERVER_HOST}:{SERVER_PORT}")
        print(f"📊 Tick rate: {TICK_RATE}")
        print(f"⚙️  Физика: гравитация={GRAVITY}, скорость={PLAYER_SPEED}, прыжок={JUMP_SPEED}")

        # Запускаем игровой цикл и сервер одновременно
        game_task = asyncio.create_task(self.game_loop())

        async with websockets.serve(self.handle_client, SERVER_HOST, SERVER_PORT):
            await game_task


async def main():
    server = GameServer()
    await server.run()


if __name__ == "__main__":
    asyncio.run(main())