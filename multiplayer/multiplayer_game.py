"""
Мультиплеерный режим игры - отдельный файл для сетевой игры
Запускает игру с подключением к серверу
"""

import arcade
import asyncio
import json
import os
import sys
import logging
from typing import Optional, Dict, Any, Callable
from pathlib import Path

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

# ✅ Надёжное определение путей к ресурсам
def find_base_dir() -> Path:
    """Находит базовую директорию проекта с ресурсами"""
    current = Path(__file__).resolve().parent

    # Проверяем возможные расположения
    for check_path in [current, current.parent, current.parent.parent]:
        if (check_path / "models").exists():
            return check_path
    return current

BASE_DIR = find_base_dir()
logger.info(f"📁 Базовая директория: {BASE_DIR}")

# Добавляем пути для импортов
for path in [BASE_DIR, BASE_DIR / "scripts"]:
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

# ✅ Безопасные импорты с заглушками
def safe_import(module_path: str, class_name: str, fallback=None):
    """Безопасный импорт класса с заглушкой при ошибке"""
    try:
        module = __import__(module_path, fromlist=[class_name])
        return getattr(module, class_name)
    except ImportError as e:
        logger.warning(f"⚠️ Не удалось импортировать {module_path}.{class_name}: {e}")
        return fallback

# Импортируем классы игры с фоллбэками
HeroDeathKnight = safe_import("scripts.characters.hero_death_knight", "DeathKnight")
HeroWizard = safe_import("scripts.characters.hero_wizard", "Wizard")
ProjectileClass = safe_import("scripts.weapon.projectile", "Projectile")

# Заглушки если импорты не сработали
class DummySprite:
    def __init__(self, *args, **kwargs):
        self.center_x = kwargs.get('x', 0)
        self.center_y = kwargs.get('y', 0)
        self.angle = 0
        self.color = arcade.color.WHITE
    def draw(self): pass

class DummyPlayer:
    def __init__(self, *args, **kwargs):
        self.x = kwargs.get('x', 100)
        self.y = kwargs.get('y', 100)
        self.hp = 400
        self.max_hp = 400
        self.is_alive = True
        self.player_sprite = DummySprite(x=self.x, y=self.y)
    def on_update(self, dt): pass
    def draw(self):
        if self.player_sprite:
            self.player_sprite.draw()
    def on_key_press(self, *args): pass
    def on_key_release(self, *args): pass

# Используем заглушки если настоящие классы не загрузились
if HeroDeathKnight is None:
    HeroDeathKnight = DummyPlayer
if ProjectileClass is None:
    ProjectileClass = DummySprite

# Импортируем сетевой клиент
try:
    from network_client import NetworkClient
except ImportError:
    logger.error("❌ Не найден network_client.py - создайте файл с классом NetworkClient")
    sys.exit(1)

# Константы
PLAYER_SIZE = 0.1
PLAYER_SPEED = 5
GRAVITY = 0.5
JUMP_SPEED = 25
UI_MARGIN = 10


class MultiplayerPlayer:
    """Игрок в мультиплеере - упрощённая версия для отображения других игроков"""

    def __init__(self, player_id: int, x: float, y: float, is_local: bool = False):
        self.player_id = player_id
        self.x = x
        self.y = y
        self.hp = 400
        self.max_hp = 400
        self.is_alive = True
        self.facing = "right"
        self.is_attacking = False
        self.is_local = is_local
        self._last_facing = "right"  # Для предотвращения мерцания

        # Загрузка текстуры
        texture = self._load_texture()
        self.sprite = arcade.Sprite(texture, scale=PLAYER_SIZE) if texture else \
                     arcade.SpriteSolidColor(40, 60, arcade.color.BLUE if is_local else arcade.color.RED)
        self.sprite.center_x = x
        self.sprite.center_y = y

    def _load_texture(self) -> Optional[arcade.Texture]:
        """Загружает текстуру игрока"""
        paths = [
            BASE_DIR / "models" / "hero" / "death_knight" / "main_form_right.png",
            BASE_DIR / "models" / "hero" / "wizard" / "idle_right.png",
        ]
        for path in paths:
            if path.exists():
                try:
                    return arcade.load_texture(str(path))
                except Exception as e:
                    logger.warning(f"⚠️ Ошибка загрузки текстуры {path}: {e}")
        return None

    def update_from_state(self, state: Dict[str, Any]):
        """Обновление состояния от сервера"""
        self.x = state.get('x', self.x)
        self.y = state.get('y', self.y)
        self.hp = state.get('hp', self.hp)
        self.max_hp = state.get('max_hp', self.max_hp)
        self.is_alive = state.get('is_alive', self.is_alive)
        self.facing = state.get('facing', self.facing)
        self.is_attacking = state.get('is_attacking', self.is_attacking)

        # Плавное обновление позиции (интерполяция для сглаживания)
        self.sprite.center_x = self.x
        self.sprite.center_y = self.y

        # Поворот спрайта только при смене направления
        if self.facing != self._last_facing:
            self.sprite.angle = 180 if self.facing == "left" else 0
            self._last_facing = self.facing

    def draw(self):
        """Отрисовка игрока"""
        if not self.is_alive:
            return

        self.sprite.draw()
        self._draw_health_bar()

    def _draw_health_bar(self):
        """Рисует полоску здоровья"""
        if self.hp >= self.max_hp:
            return

        ratio = max(0, min(1, self.hp / self.max_hp))
        bar_width, bar_height = 40, 4
        x, y = self.sprite.center_x, self.sprite.center_y + 20

        # Фон
        arcade.draw_rectangle_filled(x, y, bar_width, bar_height, arcade.color.DARK_GRAY)
        # Заполнение
        if ratio > 0:
            fill_width = bar_width * ratio
            color = arcade.color.GREEN if ratio > 0.5 else arcade.color.ORANGE if ratio > 0.25 else arcade.color.RED
            arcade.draw_rectangle_filled(
                x - bar_width/2 + fill_width/2, y,
                fill_width, bar_height, color
            )


class MultiplayerGameView(arcade.View):
    """Представление мультиплеерной игры"""

    def __init__(self, server_url: str = "ws://localhost:8765", player_id: int = 1):
        super().__init__()

        self.server_url = server_url
        self.player_id = player_id
        self.network_client: Optional[NetworkClient] = None
        self._event_loop: Optional[asyncio.AbstractEventLoop] = None
        self._network_task: Optional[asyncio.Task] = None

        # Игровые объекты
        self.local_player = None
        self.remote_players: Dict[int, MultiplayerPlayer] = {}
        self.projectiles = arcade.SpriteList()
        self.walls = arcade.SpriteList()
        self.platforms = arcade.SpriteList()

        # Камеры
        self.camera = arcade.Camera2D()
        self.ui_camera = arcade.Camera2D()

        # Ввод
        self.key_states = {'jump': False, 'left': False, 'right': False, 'attack': False}

        # UI элементы (создаём один раз)
        self._ui_texts = {
            'fps': arcade.Text("", UI_MARGIN, 30, arcade.color.WHITE, 16),
            'connection': arcade.Text("Подключение...", UI_MARGIN, 60, arcade.color.YELLOW, 14),
            'players': arcade.Text("Игроки: 0", UI_MARGIN, 80, arcade.color.WHITE, 14),
        }
        self._hp_bar_cached = None  # Кэш для HP бара

        logger.info(f"🎮 Клиент инициализирован: игрок #{player_id}, сервер: {server_url}")

    def setup(self):
        """Инициализация игры"""
        # Создаём локального игрока
        try:
            self.local_player = HeroDeathKnight(
                x=100, y=100,
                speed=PLAYER_SPEED,
                scale=PLAYER_SIZE,
                number_player=self.player_id,
                colision_sprites=None,
                jump_speed=JUMP_SPEED,
                gravity=GRAVITY,
                hp=400
            )
        except Exception as e:
            logger.error(f"❌ Ошибка создания игрока: {e}")
            self.local_player = MultiplayerPlayer(self.player_id, 100, 100, is_local=True)

        # Настройка камеры
        self.camera.zoom = 1.2
        self.ui_camera.position = (self.window.width / 2, self.window.height / 2)

        # Запуск сети
        self._start_network()

    def _start_network(self):
        """Запуск сетевого подключения"""
        # Получаем event loop из arcade
        self._event_loop = asyncio.get_event_loop_policy().get_event_loop()

        self.network_client = NetworkClient(
            server_url=self.server_url,
            player_id=self.player_id
        )
        self.network_client.on_state_update = self._on_network_update

        async def connect():
            try:
                connected = await self.network_client.connect()
                self._ui_texts['connection'].text = "✅ Подключено" if connected else "❌ Ошибка"
                self._ui_texts['connection'].color = arcade.color.GREEN if connected else arcade.color.RED
            except Exception as e:
                logger.error(f"❌ Ошибка подключения: {e}")
                self._ui_texts['connection'].text = f"❌ {e}"
                self._ui_texts['connection'].color = arcade.color.RED

        self._network_task = self._event_loop.create_task(connect())

    def _on_network_update(self, game_state: Dict[str, Any]):
        """Обработка обновления от сервера (вызывается из сетевого потока)"""
        players_data = game_state.get('players', {})

        for pid_str, pdata in players_data.items():
            pid = int(pid_str)

            if pid == self.player_id and self.local_player:
                # Обновляем только статусные данные локального игрока
                self.local_player.hp = pdata.get('hp', self.local_player.hp)
                self.local_player.is_alive = pdata.get('is_alive', True)
            elif pid != self.player_id:
                # Обновляем/создаём удалённых игроков
                if pid not in self.remote_players:
                    self.remote_players[pid] = MultiplayerPlayer(pid, pdata.get('x', 0), pdata.get('y', 0))
                self.remote_players[pid].update_from_state(pdata)

        # Обновляем снаряды (с оптимизацией)
        projectiles_data = game_state.get('projectiles', [])
        if len(self.projectiles) != len(projectiles_data):
            self.projectiles.clear()
            for proj_data in projectiles_data:
                try:
                    proj = ProjectileClass(
                        x=proj_data.get('x', 0),
                        y=proj_data.get('y', 0),
                        direction=proj_data.get('direction', 'right'),
                        speed=50,
                        damage=proj_data.get('damage', 40),
                        scale=0.3
                    )
                    self.projectiles.append(proj)
                except Exception as e:
                    logger.debug(f"⚠️ Ошибка создания снаряда: {e}")

        # Обновляем UI
        self._ui_texts['players'].text = f"Игроки: {len(players_data)}"

    def on_update(self, delta_time: float):
        """Обновление игры"""
        # Обновляем локального игрока
        if self.local_player and self.local_player.is_alive:
            if hasattr(self.local_player, 'on_update'):
                self.local_player.on_update(delta_time)

            # Отправляем ввод на сервер
            if self.network_client and self.network_client.connected and self._event_loop:
                try:
                    # ✅ Правильное использование run_coroutine_threadsafe
                    asyncio.run_coroutine_threadsafe(
                        self.network_client.send_input(**self.key_states),
                        self._event_loop
                    )
                except Exception as e:
                    logger.debug(f"⚠️ Ошибка отправки ввода: {e}")

        # ✅ Обновление камеры с проверкой атрибутов
        if self.local_player and self.local_player.is_alive:
            target_pos = getattr(self.local_player, 'player_sprite', None)
            if target_pos and hasattr(target_pos, 'position'):
                self.camera.position = target_pos.position
            elif hasattr(self.local_player, 'x'):
                self.camera.position = (self.local_player.x, self.local_player.y)

        # Обновляем снаряды
        for proj in self.projectiles:
            if hasattr(proj, 'update'):
                proj.update(delta_time)

        # FPS counter
        if delta_time > 0:
            self._ui_texts['fps'].text = f"FPS: {int(1.0 / delta_time)}"

    def on_draw(self):
        """Отрисовка"""
        self.clear()
        arcade.set_background_color(arcade.color.BLACK)

        # === Игровой мир ===
        self.camera.use()
        self.walls.draw()
        self.platforms.draw()

        if self.local_player and self.local_player.is_alive:
            self.local_player.draw()
        for player in self.remote_players.values():
            player.draw()
        self.projectiles.draw()

        # === UI ===
        self.ui_camera.use()
        for text in self._ui_texts.values():
            text.draw()
        self._draw_local_hp_bar()

    def _draw_local_hp_bar(self):
        """Отрисовка HP бара локального игрока (оптимизировано)"""
        if not self.local_player or not self.local_player.is_alive:
            return

        current_hp = getattr(self.local_player, 'hp', 400)
        max_hp = getattr(self.local_player, 'max_hp', 400)

        if current_hp >= max_hp:
            return

        ratio = max(0, min(1, current_hp / max_hp))
        bar_width, bar_height = 200, 20
        x = UI_MARGIN + bar_width / 2
        y = self.window.height - UI_MARGIN - bar_height / 2

        # Фон
        arcade.draw_rectangle_filled(x, y, bar_width, bar_height, arcade.color.DARK_GRAY)

        # Заполнение с градиентом цвета
        if ratio > 0:
            fill_width = bar_width * ratio
            color = arcade.color.GREEN if ratio > 0.5 else arcade.color.ORANGE if ratio > 0.25 else arcade.color.RED
            arcade.draw_rectangle_filled(
                x - bar_width/2 + fill_width/2, y,
                fill_width, bar_height, color
            )

    def on_key_press(self, key, modifiers):
        """Нажатие клавиш"""
        controls = {
            1: {'jump': arcade.key.W, 'left': arcade.key.A, 'right': arcade.key.D, 'attack': arcade.key.E},
            2: {'jump': arcade.key.UP, 'left': arcade.key.LEFT, 'right': arcade.key.RIGHT, 'attack': arcade.key.NUM_0}
        }.get(self.player_id, {})

        for action, key_code in controls.items():
            if key == key_code:
                self.key_states[action] = True

        if self.local_player and hasattr(self.local_player, 'on_key_press'):
            self.local_player.on_key_press(key, modifiers)

    def on_key_release(self, key, modifiers):
        """Отпускание клавиш"""
        controls = {
            1: {'jump': arcade.key.W, 'left': arcade.key.A, 'right': arcade.key.D},
            2: {'jump': arcade.key.UP, 'left': arcade.key.LEFT, 'right': arcade.key.RIGHT}
        }.get(self.player_id, {})

        for action, key_code in controls.items():
            if key == key_code:
                self.key_states[action] = False

        if self.local_player and hasattr(self.local_player, 'on_key_release'):
            self.local_player.on_key_release(key, modifiers)

    def on_hide_view(self):
        """Очистка при скрытии"""
        if self.network_client and self._event_loop:
            try:
                asyncio.run_coroutine_threadsafe(
                    self.network_client.disconnect(),
                    self._event_loop
                )
            except Exception as e:
                logger.debug(f"⚠️ Ошибка при отключении: {e}")
        if self._network_task and not self._network_task.done():
            self._network_task.cancel()


def run_multiplayer_game(server_url: str = "ws://localhost:8765", player_id: int = 1):
    """Запуск мультиплеерной игры"""
    window = arcade.Window(
        width=1280, height=720,
        title=f"🎮 Мультиплеер - Игрок {player_id}",
        fullscreen=False
    )

    game_view = MultiplayerGameView(server_url=server_url, player_id=player_id)
    window.show_view(game_view)
    game_view.setup()

    logger.info(f"🚀 Запуск игры...")
    arcade.run()


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Мультиплеерный клиент')
    parser.add_argument('--server', default='ws://localhost:8765', help='URL сервера')
    parser.add_argument('--player', type=int, default=1, help='ID игрока')
    args = parser.parse_args()

    print(f"""
🎮 Мультиплеерный клиент
━━━━━━━━━━━━━━━━━━━━━━
📡 Сервер: {args.server}
👤 Игрок: #{args.player}
📁 Ресурсы: {BASE_DIR}
    """)

    run_multiplayer_game(server_url=args.server, player_id=args.player)