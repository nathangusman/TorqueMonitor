import time
import threading
import socket
import logging
from flask import Flask, render_template
from flask_socketio import SocketIO
import odrive
from odrive.enums import *

# Suprime logs excessivos do Flask
log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)
import sys
import os

# Suporte ao PyInstaller (para encontrar a pasta templates no .exe)
if getattr(sys, 'frozen', False):
    template_dir = os.path.join(sys._MEIPASS, 'templates')
    app = Flask(__name__, template_folder=template_dir)
else:
    app = Flask(__name__)

app.config['SECRET_KEY'] = 'odrive_secret!'
app.config['TEMPLATES_AUTO_RELOAD'] = True
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

my_drive = None
bg_thread = None
thread_lock = threading.Lock()

def odrive_monitor_thread():
    global my_drive
    
    while True:
        try:
            if my_drive is None:
                socketio.emit('status', {'connected': False, 'message': 'Aguardando conexão com ODrive...'})
                print("Procurando ODrive na porta USB...")
                # Procura o ODrive com um timeout curto para não travar muito tempo
                my_drive = odrive.find_any(timeout=3)
                if my_drive:
                    print("ODrive conectado com sucesso!")
                    socketio.emit('status', {'connected': True, 'message': 'ODrive Conectado!'})
            else:
                try:
                    # Extrai dados avançados para a V2 (análise de clipping)
                    kt = my_drive.axis0.motor.config.torque_constant
                    
                    try:
                        torque_estimate = my_drive.axis0.motor.torque_estimate
                    except AttributeError:
                        iq_meas = my_drive.axis0.motor.current_control.Iq_measured
                        torque_estimate = (iq_meas * kt) if iq_meas is not None else 0.0
                    
                    if torque_estimate is None:
                        torque_estimate = 0.0

                    # Correntes e Limites
                    iq_setpoint = my_drive.axis0.motor.current_control.Iq_setpoint
                    if iq_setpoint is None: iq_setpoint = 0.0
                    
                    iq_measured = my_drive.axis0.motor.current_control.Iq_measured
                    if iq_measured is None: iq_measured = 0.0
                    
                    current_limit = my_drive.axis0.motor.config.current_lim
                    if current_limit is None: current_limit = 0.0
                    
                    torque_setpoint = iq_setpoint * kt
                    
                    # Tensão e Velocidade
                    vbus_voltage = my_drive.vbus_voltage
                    if vbus_voltage is None: vbus_voltage = 0.0
                    
                    vel_estimate = my_drive.axis0.encoder.vel_estimate
                    if vel_estimate is None: vel_estimate = 0.0
                    
                    socketio.emit('torque_data', {
                        'torque': round(torque_estimate, 4),
                        'torque_setpoint': round(torque_setpoint, 4),
                        'iq_setpoint': round(iq_setpoint, 4),
                        'iq_measured': round(iq_measured, 4),
                        'current_limit': round(current_limit, 4),
                        'vbus_voltage': round(vbus_voltage, 2),
                        'vel_estimate': round(vel_estimate, 2),
                        'timestamp': time.time()
                    })
                except Exception as inner_e:
                    print(f"Erro ao ler dados do ODrive: {inner_e}")
                    pass
                
                # Atualiza a 20 vezes por segundo (20Hz)
                time.sleep(0.05)
                
        except Exception as e:
            # Caso a conexão caia ou USB desconecte
            print(f"Conexão com ODrive perdida: {e}")
            my_drive = None
            socketio.emit('status', {'connected': False, 'message': 'Conexão Perdida. Reconectando...'})
            time.sleep(2)

@app.route('/')
def index():
    return render_template('index.html')

@socketio.on('connect')
def handle_connect():
    global bg_thread, my_drive
    print('Novo cliente web conectado (celular/navegador)')
    
    # Envia o status atual imediatamente para quem acabou de conectar
    if my_drive is not None:
        socketio.emit('status', {'connected': True, 'message': 'ODrive Conectado!'})
    else:
        socketio.emit('status', {'connected': False, 'message': 'Aguardando conexão com ODrive...'})

    with thread_lock:
        if bg_thread is None:
            bg_thread = socketio.start_background_task(odrive_monitor_thread)

def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))
        IP = s.getsockname()[0]
    except Exception:
        IP = '127.0.0.1'
    finally:
        s.close()
    return IP

if __name__ == '__main__':
    local_ip = get_local_ip()
    print("=====================================================")
    print("  SERVIDOR WEB DO ODRIVE INICIADO                    ")
    print("=====================================================")
    print("Para acessar pelo CELULAR:")
    print("1. Certifique-se de que o celular está no mesmo Wi-Fi deste computador")
    print("2. Abra o navegador no celular e acesse o link abaixo:")
    print(f"   ->  http://{local_ip}:5000")
    print("=====================================================")
    
    # Roda em 0.0.0.0 para liberar o acesso pela rede local
    socketio.run(app, host='0.0.0.0', port=5000, debug=False, allow_unsafe_werkzeug=True)
