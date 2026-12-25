"""Sons do sistema para os apps do projeto: som.tocar('trash-empty'), som.alerta(), som.ligar_beep().

Os sons vêm do pacote de marca ativo (marca/<pacote>/sons/: alertas/<id>.oga, <evento>.oga com os nomes do tema
de som do freedesktop, inicializacao.oga e sons.json). As escolhas do usuário ficam em ~/.config/macbook-som.json
(Ajustes ▸ Som ▸ Efeitos Sonoros, programa macbook-som):
- alerta: o som de alerta (id da lista; vazio = o padrão da marca), tocado no lugar do "beep";
- volume: volume dos alertas e efeitos, 0–100, relativo ao volume de saída (o de saída nunca muda aqui); a escala
  é a percebida, como a dos controles do Plasma e do macOS: o fluxo toca com (volume/100)³ (50% soa como metade).
  O mesmo valor vai para o volume do papel "Notification" do WirePlumber (os sons do KDE e do GTK, pelo
  libcanberra): um controle só, como no macOS (macbook-som volume);
- dispositivo: por onde tocam os alertas e efeitos (node.name do PipeWire; vazio = a saída selecionada);
- interface: efeitos da interface (Lixeira, captura de tela, câmera, enviado, dispositivos, carregador);
- retorno: som ao mudar o volume; inicializacao: som ao entrar na sessão.
Alertas, notificações e alarmes tocam mesmo com os efeitos da interface desligados (como no macOS).

Quem toca é o PipeWire (pw-play, com volume próprio do fluxo e media.role=Event); sem ele, paplay ou mpv.
O pw-play lê o --volume com o atof do idioma (em pt_BR "0.125" virava 0 e o som saía mudo): roda com LC_NUMERIC=C.
O fluxo leva media.name "pomar-som:<nome>" (o teste completo procura esse nome no pw-dump) e
state.restore-props=false (o WirePlumber não troca o volume do fluxo por um lembrado de outro programa).
Ambiente (testes): POMAR_SONS_DIR (pasta dos sons), POMAR_SOM_PLAYER (programa no lugar do pw-play),
POMAR_SOM_MUDO=1 (não toca nada, só decide; os apps em QT_QPA_PLATFORM=offscreen também ficam mudos).
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

__version__ = '1.0'

ARQUIVO = 'macbook-som.json'
PADRAO = {'alerta': '', 'volume': 100, 'interface': True, 'retorno': True, 'inicializacao': True, 'dispositivo': ''}

# Nomes que tocam o som de alerta escolhido
ALERTA = {'alerta', 'bell', 'bell-terminal', 'dialog-warning', 'dialog-error', 'dialog-question'}
# Efeitos da interface (desligáveis)
INTERFACE = {'trash-empty', 'trash-move', 'dock-poof', 'screen-capture', 'camera-shutter', 'countdown-tick', 'message-sent-email',
             'mail-no-new', 'device-added', 'device-removed', 'power-plug', 'power-unplug', 'complete',
             'window-attention', 'dialog-information', 'service-login', 'service-logout', 'desktop-logout',
             'chess-move', 'chess-capture', 'chess-check', 'record-start', 'record-stop'}
# Tocam com o volume do sistema, sem o volume dos alertas
CHEIO = {'alarm-clock-elapsed', 'inicializacao', 'desktop-login'}
FREEDESKTOP = Path('/usr/share/sounds/freedesktop/stereo')

try:
    import marca                     # comum/marca.py (instalado em dist-packages, ou ao lado no repositório)
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import marca
    except ImportError:
        marca = None


# ---------------------------------------------------------------- configuração
def arquivo_config():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / ARQUIVO


def config():
    try:
        with open(arquivo_config(), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    r = dict(PADRAO)
    if isinstance(d, dict):
        for k, v in PADRAO.items():
            x = d.get(k)
            if isinstance(v, bool):
                if isinstance(x, bool):
                    r[k] = x
            elif isinstance(v, int):
                if isinstance(x, (int, float)) and not isinstance(x, bool):
                    r[k] = max(0, min(100, int(round(x))))
            elif isinstance(x, str):
                r[k] = x
    return r


def gravar_config(c):
    arq = arquivo_config()
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_name(arq.name + '.novo')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({k: c.get(k, v) for k, v in PADRAO.items()}, f, ensure_ascii=False, indent=1)
        f.write('\n')
    os.replace(tmp, arq)


# ---------------------------------------------------------------- catálogo da marca
def dir_sons():
    """Pasta dos sons da marca ativa (instalada; ou, no repositório, marca/<pacote>/sons)."""
    d = os.environ.get('POMAR_SONS_DIR')
    if d:
        return Path(d)
    cands = []
    if marca is not None:
        p = marca.pasta()
        if p:
            cands.append(Path(p) / 'sons')
        cands.append(marca.base() / 'pomar' / 'sons')
    repo = Path(__file__).resolve().parent.parent / 'marca'
    cands += [Path('/usr/local/share/pomar/marca/atual/sons'), repo / 'pomar' / 'sons']
    for c in cands:
        if (c / 'sons.json').is_file():
            return c
    return cands[-1]


def catalogo():
    try:
        with open(dir_sons() / 'sons.json', encoding='utf-8') as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = {}
    c.setdefault('alertas', [])
    c.setdefault('alerta_padrao', c['alertas'][0]['id'] if c['alertas'] else '')
    return c


def alertas():
    """[{'id', 'nome'}, ...] na ordem da marca."""
    return list(catalogo()['alertas'])


def alerta_atual(c=None):
    c = c or config()
    cat = catalogo()
    ids = [a['id'] for a in cat['alertas']]
    return c['alerta'] if c['alerta'] in ids else cat['alerta_padrao']


def alarmes():
    """Toques do Relógio da marca: [{'id', 'nome'}, ...] (o primeiro da lista é o padrão, se não houver outro)."""
    return list(catalogo().get('alarmes', []))


def alarme_padrao():
    cat = catalogo()
    a = cat.get('alarmes') or []
    return cat.get('alarme_padrao') or (a[0]['id'] if a else '')


def arquivo(nome, c=None):
    """Caminho do som `nome` (evento do tema, 'alerta', 'alerta:<id>', 'alarme:<id>' ou 'inicializacao'), ou None."""
    d = dir_sons()
    if nome.startswith('/'):                # arquivo pedido por uma notificação (dica sound-file)
        f = Path(nome)
        return f if f.suffix.lower() in ('.oga', '.ogg', '.wav', '.flac', '.mp3', '.opus') and f.is_file() else None
    if nome in ALERTA:
        f = d / 'alertas' / f'{alerta_atual(c)}.oga'
    elif nome.startswith('alerta:'):
        f = d / 'alertas' / f'{nome[7:].replace("/", "")}.oga'
    elif nome.startswith('alarme:'):
        f = d / 'alarmes' / f'{nome[7:].replace("/", "")}.oga'
    else:
        f = d / f'{nome.replace("/", "")}.oga'
    if f.is_file():
        return f
    for ext in ('.oga', '.ogg', '.wav'):
        g = FREEDESKTOP / (nome + ext)
        if g.is_file():
            return g
    return None


# ---------------------------------------------------------------- decisão e reprodução
def permitido(nome, c=None):
    """O usuário quer ouvir este som agora? (efeitos, retorno do volume e inicialização são opcionais)"""
    c = c or config()
    if nome == 'audio-volume-change':
        return c['retorno']
    if nome in ('inicializacao', 'desktop-login'):
        return c['inicializacao']
    if nome in INTERFACE:
        return c['interface']
    return True


def linear(pct):
    """Volume de um controle (0–100, escala percebida, como os do Plasma/wpctl e do macOS) no volume linear do
    fluxo: (pct/100)³. 50% fica em 0,125 (−18 dB), que soa como metade."""
    p = max(0.0, min(100.0, float(pct))) / 100.0
    return p ** 3


def volume_de(nome, c=None):
    c = c or config()
    return 1.0 if nome in CHEIO or nome.startswith('alarme:') else linear(c['volume'])


def alvo_de(nome, c=None):
    """Saída dos alertas e efeitos (Ajustes ▸ Som ▸ "Reproduzir efeitos sonoros pelo"), ou None (a selecionada).
    O som de inicialização, os alarmes do Relógio e o retorno do volume (que é da saída que muda) tocam sempre na
    saída selecionada."""
    c = c or config()
    if nome in CHEIO or nome.startswith('alarme:') or nome == 'audio-volume-change':
        return None
    return c.get('dispositivo') or None


def nao_perturbe():
    """Não Perturbe ligado (Central de Controle: a unidade macbook-nao-perturbe segura as notificações)."""
    try:
        return subprocess.run(['systemctl', '--user', 'is-active', '--quiet', 'macbook-nao-perturbe'],
                              timeout=2, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def mudo():
    """Sem som: POMAR_SOM_MUDO=1, ou apps em modo offscreen (testes de unidade), salvo com um player falso."""
    if os.environ.get('POMAR_SOM_MUDO') == '1':
        return True
    return os.environ.get('QT_QPA_PLATFORM') == 'offscreen' and not os.environ.get('POMAR_SOM_PLAYER')


def comando(caminho, volume, nome, alvo=None):
    """A linha de comando que toca `caminho` com o volume do fluxo (0–1, linear), na saída `alvo` (node.name) ou
    na selecionada. Sem a saída escolhida (desligada), o PipeWire toca na selecionada."""
    rotulo = f'pomar-som:{nome}'
    p = os.environ.get('POMAR_SOM_PLAYER') or shutil.which('pw-play')
    if p and (os.path.basename(p) in ('pw-play', 'pw-cat') or os.environ.get('POMAR_SOM_PLAYER')):
        return [p, '--volume', f'{volume:.6f}', '--media-role', 'Event', *(['--target', alvo] if alvo else []),
                '-P', '{ media.name = "%s" application.name = "Pomar" application.id = "pomar-som" '
                     'state.restore-props = false state.restore-target = false }' % rotulo,
                str(caminho)]
    if shutil.which('paplay'):
        return ['paplay', f'--volume={int(round(volume ** (1 / 3) * 65536))}', '--property=media.role=event',
                *([f'--device={alvo}'] if alvo else []),
                f'--property=media.name={rotulo}', '--client-name=Pomar', str(caminho)]
    if shutil.which('mpv'):
        return ['mpv', '--no-video', '--really-quiet', '--no-config', f'--volume={int(round(volume ** (1 / 3) * 100))}',
                f'--title={rotulo}', str(caminho)]
    return None


def tocar(nome, forcar=False, espera=False, volume=None, notificacao=False):
    """Toca o som `nome` sem travar quem chamou. Devolve o processo (ou None se não tocou).
    forcar: ignora as escolhas (prévia nos Ajustes); notificacao: respeita o Não Perturbe."""
    c = config()
    if not forcar and not permitido(nome, c):
        return None
    if notificacao and not forcar and nao_perturbe():
        return None
    f = arquivo(nome, c)
    if f is None:
        return None
    v = volume_de(nome, c) if volume is None else max(0.0, min(1.0, volume))
    if v <= 0:
        return None
    cmd = comando(f, v, nome, alvo_de(nome, c))
    if not cmd or mudo():
        return None
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=not espera, env=dict(os.environ, LC_NUMERIC='C'))
    except OSError:
        return None
    if espera:
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()
    return p


def alerta():
    """O som de alerta do usuário (o "beep" dos apps)."""
    return tocar('alerta')


def ligar_beep():
    """Troca QApplication.beep() (chamado pelo código Python dos apps) pelo som de alerta da marca."""
    try:
        from PyQt5.QtWidgets import QApplication
    except ImportError:
        return False
    QApplication.beep = staticmethod(lambda: alerta() and None)
    return True
