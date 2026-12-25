#!/usr/bin/env python3
"""Testes do comum/dock_emblema.py (selo e progresso na Dock). Sem sessão: o envio pelo D-Bus fica mudo
(POMAR_DOCK_EMBLEMA_MUDO=1) e um caso confere o sinal de verdade num barramento próprio (dbus-run-session), se houver.
Uso: python3 teste_dock_emblema.py [caminho/do/dock_emblema.py]     SO=trecho filtra os casos."""
import os
import shutil
import subprocess
import sys
import traceback
from importlib.machinery import SourceFileLoader
from pathlib import Path

AQUI = Path(__file__).resolve().parent
MOD = Path(sys.argv[1] if len(sys.argv) > 1 else AQUI / 'dock_emblema.py')
os.environ['POMAR_DOCK_EMBLEMA_MUDO'] = '1'
casos = []


def caso(f):
    casos.append(f)
    return f


def novo():
    m = SourceFileLoader('dock_emblema', str(MOD)).load_module()
    m._ultimo.clear()
    m.enviados.clear()
    return m


@caso
def contagem_liga_e_desliga_o_selo():
    m = novo()
    m.contagem('macbook-correio', 3)
    assert m.enviados[-1] == ('macbook-correio', {'count': 3, 'count-visible': True}), m.enviados
    m.contagem('macbook-correio', 0)
    assert m.enviados[-1] == ('macbook-correio', {'count': 0, 'count-visible': False}), m.enviados


@caso
def nao_repete_o_mesmo_valor():
    m = novo()
    assert m.contagem('x', 2)
    assert not m.contagem('x', 2)
    assert len(m.enviados) == 1


@caso
def progresso_arredonda_e_limita():
    m = novo()
    m.progresso('arquivos', 0.421)
    assert m.enviados[-1][1] == {'progress': 0.42, 'progress-visible': True}, m.enviados
    assert not m.progresso('arquivos', 0.423)          # mesmo 1%: não envia
    m.progresso('arquivos', 7)
    assert m.enviados[-1][1] == {'progress': 1.0}, m.enviados
    m.progresso('arquivos', None)
    assert m.enviados[-1][1] == {'progress-visible': False}, m.enviados


@caso
def urgente():
    m = novo()
    m.urgente('macbook-loja')
    assert m.enviados[-1] == ('macbook-loja', {'urgent': True})


@caso
def caminho_do_objeto_valido():
    m = novo()
    c = m._caminho('macbook-loja.x')
    assert c.startswith('/com/canonical/unity/launcherentry/') and all(ch.isalnum() or ch in '/_' for ch in c), c


@caso
def variantes_do_gdbus():
    m = novo()
    assert m._gvariant(True) == '<true>' and m._gvariant(5) == '<int64 5>' and m._gvariant(0.5) == '<0.5>'


@caso
def sinal_de_verdade_no_barramento():
    # Num barramento só deste teste: o dbus-monitor vê o Update com a URI do app e o número
    if not (shutil.which('dbus-run-session') and shutil.which('dbus-monitor')):
        return
    roteiro = f'''
import os, subprocess, sys, time
mon = subprocess.Popen(['dbus-monitor', '--session', "interface='com.canonical.Unity.LauncherEntry'"],
                       stdout=subprocess.PIPE, text=True)
time.sleep(0.5)
os.environ.pop('POMAR_DOCK_EMBLEMA_MUDO', None)
from importlib.machinery import SourceFileLoader
m = SourceFileLoader('dock_emblema', {str(MOD)!r}).load_module()
m.contagem('teste-dock', 7)
time.sleep(1.0)
mon.terminate()
print(mon.communicate()[0])
'''
    amb = dict(os.environ)
    amb.pop('POMAR_DOCK_EMBLEMA_MUDO', None)
    r = subprocess.run(['dbus-run-session', '--', sys.executable, '-c', roteiro], capture_output=True, text=True,
                       timeout=30, env=amb)
    assert 'application://teste-dock.desktop' in r.stdout and 'int64 7' in r.stdout, r.stdout[-800:] + r.stderr[-400:]


def main():
    filtro = os.environ.get('SO', '')
    ok = total = 0
    for f in casos:
        nome = f.__name__.replace('_', ' ')
        if filtro and filtro not in f.__name__:
            continue
        total += 1
        try:
            f()
            ok += 1
            print(f'OK    dock_emblema: {nome}')
        except Exception as e:
            print(f'FALHA dock_emblema: {nome}\n        → {e or type(e).__name__}')
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
    print(f'== Selo da Dock: {ok}/{total} OK')
    return 0 if ok == total else 1


if __name__ == '__main__':
    sys.exit(main())
