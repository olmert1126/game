# Сеть
SERVER_HOST = '0.0.0.0'
SERVER_PORT = 8765
TICK_RATE = 60

# Геймплей (должны совпадать с основной игрой!)
GRAVITY = 0.5
PLAYER_SPEED = 5
JUMP_SPEED = 25
WORLD_BOUNDS = 10000

# Идентификаторы игроков
PLAYER_1_ID = 1  # DeathKnight
PLAYER_2_ID = 2  # Wizard

# Типы сообщений
MSG_REGISTER = 'register'
MSG_INPUT = 'input'
MSG_STATE = 'state'
MSG_ERROR = 'error'
MSG_PING = 'ping'
MSG_PONG = 'pong'