"""
Мультиплеерный режим игры - отдельный файл для сетевой игры
Запускает игру с подключением к серверу
"""

import arcade
import asyncio
import json
from typing import Optional, Dict, Any

# Импортируем сетевой клиент
from network_client import NetworkClient

# Импортируем классы из основной игры
from scripts.characters import hero_death_knight, hero_wizard
from scripts.weapon.sword import Weapon as SwordWeapon
from scripts.weapon.staff import StaffWeapon
from scripts.weapon.projectile import Projectile

# Константы
PLAYER_SIZE = 0.1
PLAYER_SPEED = 5
GRAVITY = 0.5
JUMP_SPEED = 25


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
        
        # Спрайт для отображения
        self.sprite = arcade.Sprite("models/hero/death_knight/main_form_right.png", scale=PLAYER_SIZE)
        self.sprite.center_x = x
        self.sprite.center_y = y
        
        if not is_local:
            # Для других игроков - другой цвет (инвертированный)
            self.sprite.color = (255, 100, 100)  # Красноватый оттенок
    
    def update_from_state(self, state: Dict[str, Any]):
        """Обновление состояния от сервера"""
        self.x = state.get('x', self.x)
        self.y = state.get('y', self.y)
        self.hp = state.get('hp', self.hp)
        self.max_hp = state.get('max_hp', self.max_hp)
        self.is_alive = state.get('is_alive', self.is_alive)
        self.facing = state.get('facing', self.facing)
        self.is_attacking = state.get('is_attacking', self.is_attacking)
        
        # Обновляем спрайт
        self.sprite.center_x = self.x
        self.sprite.center_y = self.y
        
        # Направление
        if self.facing == "left":
            self.sprite.texture = self.sprite.texture.flip_left_right() if self.sprite.texture else None
    
    def draw(self):
        """Отрисовка игрока"""
        if self.is_alive:
            self.sprite.draw()
            
            # HP bar над игроком
            if self.hp < self.max_hp:
                ratio = max(0, min(1, self.hp / self.max_hp))
                bar_width = 40
                bar_height = 4
                x = self.sprite.center_x
                y = self.sprite.center_y + 20
                
                # Фон
                arcade.draw_rectangle_filled(x, y, bar_width, bar_height, arcade.color.DARK_GRAY)
                # Заполнение
                fill_width = bar_width * ratio
                if fill_width > 0:
                    arcade.draw_rectangle_filled(
                        x - bar_width/2 + fill_width/2, y, 
                        fill_width, bar_height, 
                        arcade.color.GREEN
                    )


class MultiplayerGameView(arcade.View):
    """Представление мультиплеерной игры"""
    
    def __init__(self, server_url: str = "ws://localhost:8765", player_id: int = 1):
        super().__init__()
        
        self.server_url = server_url
        self.player_id = player_id
        self.network_client: Optional[NetworkClient] = None
        
        # Локальный игрок
        self.local_player = None
        self.camera = None
        self.ui_camera = None
        
        # Другие игроки
        self.remote_players: Dict[int, MultiplayerPlayer] = {}
        
        # Снаряды
        self.projectiles = arcade.SpriteList()
        
        # Стены и платформы (заглушка)
        self.walls = arcade.SpriteList()
        self.platforms = arcade.SpriteList()
        
        # Ввод
        self.key_states = {
            'jump': False,
            'left': False,
            'right': False,
            'attack': False
        }
        
        # UI
        self.fps_text = arcade.Text("", 10, 30, arcade.color.WHITE, 16)
        self.connection_text = arcade.Text("Подключение...", 10, 60, arcade.color.YELLOW, 14)
        self.players_text = arcade.Text("Игроки: 0", 10, 80, arcade.color.WHITE, 14)
        
        # Загруем текстуры
        try:
            self.hp_bar_texture = arcade.load_texture("models/UI/HP_bar.png")
        except:
            self.hp_bar_texture = None
        
        # Планировщик для асинхронных задач
        self._asyncio_loop = None
        self._network_task = None
        
    def setup(self):
        """Инициализация игры"""
        # Создаём локального игрока
        self.local_player = hero_death_knight.DeathKnight(
            x=100, y=100,
            speed=PLAYER_SPEED,
            scale=PLAYER_SIZE,
            number_player=self.player_id,
            colision_sprites=None,  # Пока без коллизий
            jump_speed=JUMP_SPEED,
            gravity=GRAVITY,
            hp=400
        )
        
        # Камера
        self.camera = arcade.Camera2D()
        self.camera.zoom = 1.2
        
        self.ui_camera = arcade.Camera2D()
        
        # Запускаем сетевое подключение
        self._start_network()
    
    def _start_network(self):
        """Запуск сетевого подключения"""
        # Создаём event loop если нет
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        
        self._asyncio_loop = loop
        
        # Создаём клиента
        self.network_client = NetworkClient(
            server_url=self.server_url,
            player_id=self.player_id
        )
        
        # Устанавливаем callback
        self.network_client.on_state_update = self._on_network_update
        
        # Запускаем подключение
        async def connect_task():
            connected = await self.network_client.connect()
            if not connected:
                self.connection_text.text = "❌ Ошибка подключения"
                self.connection_text.color = arcade.color.RED
            else:
                self.connection_text.text = "✅ Подключено"
                self.connection_text.color = arcade.color.GREEN
        
        # Запускаем в фоне
        self._network_task = loop.create_task(connect_task())
    
    def _on_network_update(self, game_state: Dict[str, Any]):
        """Обработка обновления от сервера"""
        players_data = game_state.get('players', {})
        
        # Обновляем remote игроков
        for pid_str, pdata in players_data.items():
            pid = int(pid_str)
            
            if pid == self.player_id:
                # Это мы - обновляем локального
                if self.local_player:
                    self.local_player.hp = pdata.get('hp', self.local_player.hp)
                    self.local_player.is_alive = pdata.get('is_alive', True)
            else:
                # Другой игрок
                if pid not in self.remote_players:
                    # Создаём нового
                    self.remote_players[pid] = MultiplayerPlayer(
                        player_id=pid,
                        x=pdata.get('x', 0),
                        y=pdata.get('y', 0),
                        is_local=False
                    )
                
                # Обновляем
                self.remote_players[pid].update_from_state(pdata)
        
        # Обновляем снаряды
        projectiles_data = game_state.get('projectiles', [])
        self.projectiles.clear()
        
        for proj_data in projectiles_data:
            if proj_data.get('owner_id') != self.player_id:
                # Чужие снаряды отображаем
                proj = Projectile(
                    x=proj_data.get('x', 0),
                    y=proj_data.get('y', 0),
                    direction=proj_data.get('direction', 'right'),
                    speed=50,
                    damage=proj_data.get('damage', 40),
                    scale=0.3
                )
                self.projectiles.append(proj)
        
        # Обновляем UI
        self.players_text.text = f"Игроки: {len(players_data)}"
    
    def on_update(self, delta_time: float):
        """Обновление игры"""
        # Обновляем локального игрока
        if self.local_player and self.local_player.is_alive:
            self.local_player.on_update(delta_time)
            
            # Отправляем ввод на сервер
            if self.network_client and self.network_client.connected:
                asyncio.run_coroutine_threadsafe(
                    self.network_client.send_input(
                        jump=self.key_states['jump'],
                        left=self.key_states['left'],
                        right=self.key_states['right'],
                        attack=self.key_states['attack']
                    ),
                    self._asyncio_loop
                )
        
        # Обновляем камеру
        if self.local_player and self.local_player.is_alive:
            self.camera.position = self.local_player.player_sprite.position
        
        # Обновляем снаряды
        for proj in self.projectiles:
            proj.update(delta_time)
        
        # FPS
        if delta_time > 0:
            fps = 1.0 / delta_time
            self.fps_text.text = f"FPS: {int(fps)}"
    
    def on_draw(self):
        """Отрисовка"""
        self.clear()
        arcade.set_background_color(arcade.color.BLACK)
        
        # Игровой мир
        self.camera.use()
        
        # Рисуем стены/платформы (если есть)
        self.walls.draw()
        self.platforms.draw()
        
        # Локальный игрок
        if self.local_player and self.local_player.is_alive:
            self.local_player.draw()
        
        # Remote игроки
        for player in self.remote_players.values():
            player.draw()
        
        # Снаряды
        self.projectiles.draw()
        
        # UI
        self.ui_camera.use()
        self.fps_text.draw()
        self.connection_text.draw()
        self.players_text.draw()
        
        # HP бар локального игрока
        if self.local_player and self.local_player.is_alive:
            if self.hp_bar_texture:
                hp_sprite = arcade.Sprite(self.hp_bar_texture, scale=0.5)
                hp_sprite.center_x = hp_sprite.width / 2
                hp_sprite.center_y = self.window.height - hp_sprite.height / 2
                hp_sprite.draw()
                
                # Заполнение
                ratio = max(0, min(1, self.local_player.hp / self.local_player.max_hp))
                bar_width = self.hp_bar_texture.width * 0.5 * 0.9
                bar_height = self.hp_bar_texture.height * 0.5 * 0.5
                fill_width = bar_width * ratio
                
                if fill_width > 0:
                    arcade.draw_rectangle_filled(
                        hp_sprite.center_x - bar_width/2 + fill_width/2,
                        hp_sprite.center_y,
                        fill_width, bar_height,
                        arcade.color.GREEN
                    )
    
    def on_key_press(self, key, modifiers):
        """Нажатие клавиш"""
        if self.player_id == 1:
            # Управление для игрока 1 (WASD)
            if key == arcade.key.W:
                self.key_states['jump'] = True
            elif key == arcade.key.A:
                self.key_states['left'] = True
            elif key == arcade.key.D:
                self.key_states['right'] = True
            elif key == arcade.key.E:
                self.key_states['attack'] = True
        elif self.player_id == 2:
            # Управление для игрока 2 (стрелки)
            if key == arcade.key.UP:
                self.key_states['jump'] = True
            elif key == arcade.key.LEFT:
                self.key_states['left'] = True
            elif key == arcade.key.RIGHT:
                self.key_states['right'] = True
            elif key == arcade.key.NUM_0:
                self.key_states['attack'] = True
        
        # Пробуем передать в локального игрока тоже (для локальной физики)
        if self.local_player:
            self.local_player.on_key_press(key, modifiers)
    
    def on_key_release(self, key, modifiers):
        """Отпускание клавиш"""
        if self.player_id == 1:
            if key == arcade.key.W:
                self.key_states['jump'] = False
            elif key in (arcade.key.A, arcade.key.D):
                self.key_states['left'] = False
                self.key_states['right'] = False
        elif self.player_id == 2:
            if key == arcade.key.UP:
                self.key_states['jump'] = False
            elif key in (arcade.key.LEFT, arcade.key.RIGHT):
                self.key_states['left'] = False
                self.key_states['right'] = False
        
        if self.local_player:
            self.local_player.on_key_release(key, modifiers)
    
    def on_hide_view(self):
        """Скрытие представления - очистка ресурсов"""
        if self.network_client:
            # Запускаем отключение
            async def disconnect():
                await self.network_client.disconnect()
            
            if self._asyncio_loop:
                asyncio.run_coroutine_threadsafe(disconnect(), self._asyncio_loop)


def run_multiplayer_game(server_url: str = "ws://localhost:8765", player_id: int = 1):
    """Запуск мультиплеерной игры"""
    window = arcade.Window(
        width=1280,
        height=720,
        title=f"Мультиплеер - Игрок {player_id}",
        fullscreen=False
    )
    
    game_view = MultiplayerGameView(server_url=server_url, player_id=player_id)
    window.show_view(game_view)
    game_view.setup()
    
    arcade.run()


if __name__ == '__main__':
    import sys
    
    # Парсим аргументы командной строки
    server = "ws://localhost:8765"
    pid = 1
    
    if len(sys.argv) > 1:
        server = sys.argv[1]
    if len(sys.argv) > 2:
        pid = int(sys.argv[2])
    
    print(f"🎮 Запуск мультиплеера...")
    print(f"   Сервер: {server}")
    print(f"   Игрок: {pid}")
    
    run_multiplayer_game(server_url=server, player_id=pid)
