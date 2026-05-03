"""
Сетевой клиент для мультиплеерной игры
Подключается к серверу и синхронизирует состояние
"""

import asyncio
import json
import websockets
from typing import Optional, Callable, Dict, Any


class NetworkClient:
    """Клиент для подключения к игровому серверу"""
    
    def __init__(self, server_url: str = "ws://localhost:8765", player_id: int = 1):
        self.server_url = server_url
        self.player_id = player_id
        self.websocket: Optional[websockets.WebSocketClientProtocol] = None
        self.connected = False
        self.game_state: Dict[str, Any] = {}
        self.on_state_update: Optional[Callable] = None
        self._receive_task: Optional[asyncio.Task] = None
        
    async def connect(self) -> bool:
        """Подключение к серверу"""
        try:
            self.websocket = await websockets.connect(self.server_url)
            
            # Отправляем регистрацию
            await self.websocket.send(json.dumps({
                'player_id': self.player_id
            }))
            
            self.connected = True
            print(f"✅ Подключено к серверу {self.server_url} как игрок {self.player_id}")
            
            # Запускаем получение сообщений
            self._receive_task = asyncio.create_task(self._receive_loop())
            
            return True
            
        except Exception as e:
            print(f"❌ Ошибка подключения: {e}")
            self.connected = False
            return False
    
    async def disconnect(self):
        """Отключение от сервера"""
        self.connected = False
        
        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass
        
        if self.websocket:
            try:
                await self.websocket.send(json.dumps({'type': 'disconnect'}))
                await self.websocket.close()
            except:
                pass
            
        print("🔌 Отключено от сервера")
    
    async def _receive_loop(self):
        """Цикл получения сообщений от сервера"""
        try:
            async for message in self.websocket:
                try:
                    data = json.loads(message)
                    self.game_state = data
                    
                    # Вызываем callback если есть
                    if self.on_state_update:
                        self.on_state_update(data)
                        
                except json.JSONDecodeError:
                    pass
                    
        except websockets.exceptions.ConnectionClosed:
            print("⚠️ Соединение закрыто сервером")
            self.connected = False
        except asyncio.CancelledError:
            pass
    
    async def send_input(self, jump: bool = False, left: bool = False, 
                         right: bool = False, attack: bool = False):
        """Отправка ввода на сервер"""
        if not self.connected or not self.websocket:
            return
            
        try:
            await self.websocket.send(json.dumps({
                'type': 'input',
                'input': {
                    'jump': jump,
                    'left': left,
                    'right': right,
                    'attack': attack
                }
            }))
        except Exception as e:
            print(f"⚠️ Ошибка отправки ввода: {e}")
            self.connected = False
    
    def get_player_state(self, player_id: Optional[int] = None) -> Optional[Dict]:
        """Получение состояния игрока"""
        if player_id is None:
            player_id = self.player_id
            
        players = self.game_state.get('players', {})
        return players.get(str(player_id), players.get(player_id))
    
    def get_all_players(self) -> Dict:
        """Получение всех игроков"""
        return self.game_state.get('players', {})
    
    def get_projectiles(self) -> list:
        """Получение снарядов"""
        return self.game_state.get('projectiles', [])
    
    def get_level(self) -> int:
        """Получение текущего уровня"""
        return self.game_state.get('level', 1)


# Тестовый запуск
async def test_client():
    client = NetworkClient(player_id=1)
    
    if await client.connect():
        # Пример получения состояния
        await asyncio.sleep(1)
        print("Состояние:", client.game_state)
        
        # Пример отправки ввода
        await client.send_input(right=True)
        await asyncio.sleep(0.5)
        await client.send_input(right=False)
        
        await asyncio.sleep(2)
        await client.disconnect()


if __name__ == '__main__':
    asyncio.run(test_client())
