"""
Мультиплеерный сервер для игры на Python/Arcade
Запускается на VPS, хранит состояние игры и рассылает обновления клиентам
"""

import asyncio
import json
import time
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional
import websockets
from websockets.server import serve

# Константы игры
TICK_RATE = 60  # обновлений в секунду
GRAVITY = 0.5
PLAYER_SPEED = 5
JUMP_SPEED = 25


@dataclass
class PlayerState:
    """Состояние игрока для передачи по сети"""
    player_id: int
    x: float
    y: float
    change_x: float
    change_y: float
    hp: int
    max_hp: int
    is_alive: bool
    facing: str
    is_attacking: bool
    weapon_type: Optional[str] = None
    
    def to_dict(self):
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data):
        return cls(**data)


@dataclass
class GameState:
    """Полное состояние игры"""
    players: Dict[int, dict]
    projectiles: List[dict]
    level: int
    timestamp: float
    
    def to_json(self):
        return json.dumps({
            'players': self.players,
            'projectiles': self.projectiles,
            'level': self.level,
            'timestamp': self.timestamp
        })


class GameServer:
    """Авторитетный игровой сервер"""
    
    def __init__(self, host='0.0.0.0', port=8765):
        self.host = host
        self.port = port
        self.clients: Dict[int, websockets.WebSocketServerProtocol] = {}
        self.player_states: Dict[int, PlayerState] = {}
        self.projectiles: List[dict] = []
        self.current_level = 1
        self.last_tick = time.time()
        self.tick_count = 0
        
        # Карты для коллизий (упрощённо)
        self.walls = []  # [(x, y, width, height), ...]
        
        print(f"🎮 Сервер запущен на {host}:{port}")
        print(f"📡 Tick rate: {TICK_RATE} Гц")
        
    async def register(self, websocket, player_id: int):
        """Регистрация игрока"""
        self.clients[player_id] = websocket
        print(f"✅ Игрок {player_id} подключился (всего: {len(self.clients)})")
        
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
        
        # Отправляем текущее состояние всем
        await self.broadcast_state()
    
    async def unregister(self, player_id: int):
        """Отключение игрока"""
        if player_id in self.clients:
            del self.clients[player_id]
        if player_id in self.player_states:
            del self.player_states[player_id]
        print(f"❌ Игрок {player_id} отключился (осталось: {len(self.clients)})")
        await self.broadcast_state()
    
    async def handle_input(self, player_id: int, input_data: dict):
        """Обработка ввода от клиента"""
        if player_id not in self.player_states:
            return
            
        state = self.player_states[player_id]
        
        # Применяем ввод
        if 'jump' in input_data and input_data['jump'] and state.is_alive:
            # Проверка возможности прыжка (упрощённо - если на "земле")
            if state.change_y == 0:
                state.change_y = JUMP_SPEED
        
        if 'left' in input_data:
            state.change_x = -PLAYER_SPEED if input_data['left'] else 0
            if input_data['left']:
                state.facing = "left"
                
        if 'right' in input_data:
            state.change_x = PLAYER_SPEED if input_data['right'] else 0
            if input_data['right']:
                state.facing = "right"
        
        if 'attack' in input_data and input_data['attack']:
            state.is_attacking = True
            # Создаём снаряд для волшебника (игрок 2)
            if player_id == 2:
                projectile_x = state.x + (30 if state.facing == "right" else -30)
                self.projectiles.append({
                    'id': f"{player_id}_{self.tick_count}",
                    'x': projectile_x,
                    'y': state.y,
                    'direction': state.facing,
                    'damage': 40,
                    'owner_id': player_id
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
            
            # Сброс атаки
            if state.is_attacking:
                state.is_attacking = False
        
        # Обновление снарядов
        for proj in self.projectiles[:]:
            speed = 50
            proj['x'] += speed if proj['direction'] == "right" else -speed
            
            # Удаление снарядов за пределами
            if abs(proj['x'] - proj.get('start_x', proj['x'])) > 2000:
                self.projectiles.remove(proj)
    
    async def broadcast_state(self):
        """Отправка состояния всем клиентам"""
        if not self.clients:
            return
        
        game_state = GameState(
            players={pid: state.to_dict() for pid, state in self.player_states.items()},
            projectiles=self.projectiles,
            level=self.current_level,
            timestamp=time.time()
        )
        
        message = game_state.to_json()
        
        # Отправляем всем подключенным
        disconnected = []
        for player_id, websocket in self.clients.items():
            try:
                await websocket.send(message)
            except websockets.exceptions.ConnectionClosed:
                disconnected.append(player_id)
        
        # Обрабатываем отключения
        for player_id in disconnected:
            await self.unregister(player_id)
    
    async def game_loop(self):
        """Основной игровой цикл"""
        while True:
            tick_start = time.time()
            
            # Обновляем физику
            self.update_physics()
            self.tick_count += 1
            
            # Рассылаем состояние
            await self.broadcast_state()
            
            # Поддержание tick rate
            elapsed = time.time() - tick_start
            tick_duration = 1.0 / TICK_RATE
            if elapsed < tick_duration:
                await asyncio.sleep(tick_duration - elapsed)
    
    async def handler(self, websocket, path):
        """Обработчик подключений"""
        player_id = None
        try:
            # Первое сообщение - регистрация с ID
            init_msg = await websocket.recv()
            data = json.loads(init_msg)
            player_id = data.get('player_id')
            
            if not player_id:
                player_id = len(self.clients) + 1
            
            await self.register(websocket, player_id)
            
            # Обработка входящих сообщений
            async for message in websocket:
                try:
                    data = json.loads(message)
                    if 'type' in data:
                        if data['type'] == 'input':
                            await self.handle_input(player_id, data.get('input', {}))
                        elif data['type'] == 'disconnect':
                            break
                except json.JSONDecodeError:
                    pass
                    
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            if player_id:
                await self.unregister(player_id)
    
    async def run(self):
        """Запуск сервера"""
        async with serve(self.handler, self.host, self.port):
            # Запускаем игровой цикл в фоне
            game_task = asyncio.create_task(self.game_loop())
            await game_task


async def main():
    server = GameServer(host='0.0.0.0', port=8765)
    await server.run()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n🛑 Сервер остановлен")
