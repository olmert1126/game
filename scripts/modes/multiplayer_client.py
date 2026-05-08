
import asyncio
import json
import websockets
from typing import Optional, Callable, Dict, Any


class MultiplayerClient:
    """Клиент для подключения к игровому серверу"""

    def __init__(self, server_host: str = 'localhost', server_port: int = 8765):
        self.server_uri = f"ws://{server_host}:{server_port}"
        self.websocket: Optional[websockets.WebSocketClientProtocol] = None
        self.player_id: Optional[str] = None
        self.player_data: Optional[Dict] = None

        # Текущее состояние игры от сервера
        self.game_state: Dict[str, Any] = {
            'players': {},
            'monsters': {},
            'projectiles': {},
            'hits': []
        }

        # Ввод игрока
        self.input_state = {
            'left': False,
            'right': False,
            'jump': False,
            'attack': False
        }

        self.is_connected = False
        self._receive_task: Optional[asyncio.Task] = None

    async def connect(self, character_type: str = "death_knight") -> bool:
        """Подключается к серверу и регистрирует игрока"""
        try:
            self.websocket = await websockets.connect(self.server_uri)
            self.is_connected = True

            # Регистрируемся
            await self.send({
                'type': 'register',
                'character': character_type
            })

            # Ждём подтверждения регистрации
            response = await self.websocket.recv()
            data = json.loads(response)

            if data.get('type') == 'registered':
                self.player_id = data['player_id']
                self.player_data = data['player_data']
                print(f"✅ Подключён как {self.player_id}")

                # Запускаем задачу получения данных
                self._receive_task = asyncio.create_task(self._receive_loop())
                return True

            return False

        except Exception as e:
            print(f"❌ Ошибка подключения: {e}")
            self.is_connected = False
            return False

    async def _receive_loop(self):
        """Цикл получения данных от сервера"""
        try:
            async for message in self.websocket:
                data = json.loads(message)

                if data.get('type') == 'state':
                    self.game_state = data['data']

                elif data.get('type') == 'error':
                    print(f"⚠️  Ошибка от сервера: {data.get('message')}")

        except websockets.ConnectionClosed:
            print("🔌 Соединение разорвано")
            self.is_connected = False
        except Exception as e:
            print(f"❌ Ошибка получения: {e}")
            self.is_connected = False

    async def send_input(self):
        """Отправляет текущее состояние ввода на сервер"""
        if not self.is_connected or not self.websocket:
            return

        await self.send({
            'type': 'input',
            'input': self.input_state.copy()
        })

    async def send(self, data: Dict):
        """Отправляет сообщение на сервер"""
        if self.websocket and self.is_connected:
            try:
                await self.websocket.send(json.dumps(data))
            except Exception as e:
                print(f"❌ Ошибка отправки: {e}")
                self.is_connected = False

    def set_key(self, key: str, pressed: bool):
        """Устанавливает состояние клавиши"""
        key_map = {
            'A': 'left', 'D': 'right', 'W': 'jump',
            'LEFT': 'left', 'RIGHT': 'right', 'UP': 'jump',
            'E': 'attack', 'NUM_0': 'attack'
        }

        if key in key_map:
            self.input_state[key_map[key]] = pressed

    def get_other_players(self) -> Dict:
        """Возвращает данные о других игроках"""
        if not self.player_id:
            return self.game_state.get('players', {})

        return {
            pid: pdata for pid, pdata in self.game_state.get('players', {}).items()
            if pid != self.player_id
        }

    def get_monsters(self) -> Dict:
        """Возвращает данные о монстрах"""
        return self.game_state.get('monsters', {})

    def get_projectiles(self) -> Dict:
        """Возвращает данные о снарядах"""
        return self.game_state.get('projectiles', {})

    def get_hits(self) -> list:
        """Возвращает активные хитбоксы атак"""
        return self.game_state.get('hits', [])

    def get_my_player_data(self) -> Optional[Dict]:
        """Возвращает данные моего игрока от сервера"""
        if not self.player_id:
            return None
        return self.game_state.get('players', {}).get(self.player_id)

    async def disconnect(self):
        """Отключается от сервера"""
        self.is_connected = False

        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass

        if self.websocket:
            await self.websocket.close()
            self.websocket = None

        print("🔌 Отключён от сервера")


# Синхронная обёртка для использования в arcade
class SyncMultiplayerClient:
    """Синхронная обёртка для использования в arcade игре"""

    def __init__(self, server_host: str = 'localhost', server_port: int = 8765):
        self.client = MultiplayerClient(server_host, server_port)
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

    def connect(self, character_type: str = "death_knight") -> bool:
        """Синхронное подключение"""
        return self.loop.run_until_complete(self.client.connect(character_type))

    def send_input(self):
        """Синхронная отправка ввода"""
        self.loop.run_until_complete(self.client.send_input())

    def set_key(self, key: str, pressed: bool):
        """Устанавливает состояние клавиши"""
        self.client.set_key(key, pressed)

    def get_other_players(self) -> Dict:
        """Возвращает данные о других игроках"""
        return self.client.get_other_players()

    def get_monsters(self) -> Dict:
        """Возвращает данные о монстрах"""
        return self.client.get_monsters()

    def get_projectiles(self) -> Dict:
        """Возвращает данные о снарядах"""
        return self.client.get_projectiles()

    def get_hits(self) -> list:
        """Возвращает активные хитбоксы атак"""
        return self.client.get_hits()

    def get_my_player_data(self) -> Optional[Dict]:
        """Возвращает данные моего игрока от сервера"""
        return self.client.get_my_player_data()

    @property
    def is_connected(self) -> bool:
        return self.client.is_connected

    @property
    def player_id(self) -> Optional[str]:
        return self.client.player_id

    @property
    def player_data(self) -> Optional[Dict]:
        return self.client.player_data

    @property
    def game_state(self) -> Dict:
        return self.client.game_state

    def disconnect(self):
        """Синхронное отключение"""
        self.loop.run_until_complete(self.client.disconnect())
        self.loop.close()