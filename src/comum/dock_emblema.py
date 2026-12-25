"""Selo e barra de progresso no ícone do app na Dock (com.canonical.Unity.LauncherEntry, que a Dock escuta).

    import dock_emblema
    dock_emblema.contagem('macbook-correio', 3)        # selo vermelho "3"; 0 tira o selo
    dock_emblema.progresso('arquivos', 0.42)           # barra no ícone; None tira a barra
    dock_emblema.urgente('macbook-loja', True)         # pede atenção (o ícone pula)

O app é o nome do .desktop sem a extensão. Só manda o sinal quando o valor muda (a barra, de 1 em 1%).
Envia pelo dbus-python; sem ele, pelo `gdbus emit`. Nunca levanta exceção: sem Dock, nada acontece.
Ambiente (testes): POMAR_DOCK_EMBLEMA_MUDO=1 não envia nada, só guarda em `enviados`.
"""
import os
import shutil
import subprocess

__version__ = '1.0'

_ultimo = {}     # app -> {propriedade: valor} já enviado
enviados = []    # (app, propriedades) enviados nesta execução (testes)


def _caminho(app):
    # um objeto por app; o caminho só precisa ser válido e estável
    return '/com/canonical/unity/launcherentry/' + ''.join(c if c.isalnum() else '_' for c in app)


def _gvariant(v):
    if isinstance(v, bool):
        return '<true>' if v else '<false>'
    if isinstance(v, int):
        return f'<int64 {v}>'
    return f'<{float(v)!r}>'


def _enviar(app, props):
    novo = {k: v for k, v in props.items() if _ultimo.get(app, {}).get(k) != v}
    if not novo:
        return False
    _ultimo.setdefault(app, {}).update(novo)
    enviados.append((app, dict(novo)))
    if os.environ.get('POMAR_DOCK_EMBLEMA_MUDO'):
        return True
    uri = f'application://{app}.desktop'
    try:
        import dbus
        sinal = dbus.lowlevel.SignalMessage(_caminho(app), 'com.canonical.Unity.LauncherEntry', 'Update')
        conv = {k: (dbus.Boolean(v) if isinstance(v, bool) else dbus.Int64(v) if isinstance(v, int) else dbus.Double(v))
                for k, v in novo.items()}
        sinal.append(uri, signature='s')
        sinal.append(conv, signature='a{sv}')
        dbus.SessionBus().send_message(sinal)
        return True
    except Exception:
        pass
    if shutil.which('gdbus'):
        mapa = '{' + ', '.join(f"'{k}': {_gvariant(v)}" for k, v in novo.items()) + '}'
        try:
            subprocess.Popen(['gdbus', 'emit', '--session', '--object-path', _caminho(app),
                              '--signal', 'com.canonical.Unity.LauncherEntry.Update', uri, mapa],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    return True


def contagem(app, n):
    """Número no selo vermelho; 0 ou None tira o selo."""
    n = int(n or 0)
    return _enviar(app, {'count': max(0, n), 'count-visible': n > 0})


def progresso(app, fracao):
    """Barra de progresso de 0 a 1; None tira a barra. Arredonda a 1% para não inundar o barramento."""
    if fracao is None:
        return _enviar(app, {'progress-visible': False})
    f = round(min(1.0, max(0.0, float(fracao))), 2)
    return _enviar(app, {'progress': f, 'progress-visible': True})


def urgente(app, sim=True):
    """Pede atenção: o ícone pula na Dock até o app ser aberto (ou até chamar com sim=False)."""
    return _enviar(app, {'urgent': bool(sim)})
