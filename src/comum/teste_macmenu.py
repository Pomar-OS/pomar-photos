#!/usr/bin/env python3
"""Testes do macmenu (menu de texto do Mac e menus sem ícones), sem tela.
Uso: python3 teste_macmenu.py [caminho/do/macmenu.py]     SO=trecho filtra os casos; DEPURAR=1 mostra o erro inteiro."""
import os
import sys
import traceback
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
CAMINHO = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'macmenu.py')

from PyQt5.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PyQt5.QtGui import QContextMenuEvent  # noqa: E402
from PyQt5.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit  # noqa: E402

app = QApplication(sys.argv)
ld = SourceFileLoader('macmenu', CAMINHO)
mm = module_from_spec(spec_from_loader('macmenu', ld))
ld.exec_module(mm)
chamadas = []
mm.executar = lambda *a: chamadas.append(a) or True
T = mm.textos
casos = []


def caso(nome):
    def deco(f):
        casos.append((nome, f))
        return f
    return deco


def linha(texto='Olá mundo bonito', sel=None, **k):
    w = QLineEdit(texto, **k)
    if sel:
        w.setSelection(*sel)
    return w


def area_texto(classe, texto, sel=None):
    w = classe()
    w.setPlainText(texto)
    if sel:
        c = w.textCursor()
        c.setPosition(sel[0])
        c.setPosition(sel[0] + sel[1], c.KeepAnchor)
        w.setTextCursor(c)
    return w


COM_SELECAO = ['Pesquisar com Google', '—', 'Recortar', 'Copiar', 'Colar', '—',
               ['Transformações', ['Maiúsculas', 'Minúsculas', 'Iniciais Maiúsculas']], '—',
               ['Fala', ['Começar a Falar', 'Parar de Falar']]]


@caso('Com seleção: itens e ordem do macOS, sem ícones')
def _():
    m = mm.menu_texto(linha(sel=(4, 5)))
    assert T(m) == COM_SELECAO, T(m)
    for a in m.actions():
        assert a.icon().isNull(), a.text()


@caso('Sem seleção: Colar e Selecionar Tudo')
def _():
    app.clipboard().setText('x')
    assert T(mm.menu_texto(linha()), True) == ['Colar', '—', 'Selecionar Tudo']
    app.clipboard().clear()
    assert T(mm.menu_texto(linha('')), True) == ['Colar (x)', '—', 'Selecionar Tudo (x)']


@caso('Só leitura: só Copiar, e Pesquisar com Google com seleção')
def _():
    assert T(mm.menu_texto(linha(readOnly=True)), True) == ['Copiar (x)']
    assert T(mm.menu_texto(linha(sel=(0, 3), readOnly=True))) == ['Pesquisar com Google', '—', 'Copiar']
    w = area_texto(QPlainTextEdit, 'abc def', (0, 3))
    w.setReadOnly(True)
    assert T(mm.menu_texto(w)) == ['Pesquisar com Google', '—', 'Copiar']


@caso('Senha: sem Copiar nem Recortar')
def _():
    w = linha('segredo', sel=(0, 7))
    w.setEchoMode(QLineEdit.Password)
    t = T(mm.menu_texto(w))
    assert 'Copiar' not in t and 'Recortar' not in t and 'Pesquisar com Google' not in t, t
    assert 'Colar' in t


@caso('Recortar, Copiar e Colar funcionam')
def _():
    w = linha(sel=(0, 3))
    mm.achar(mm.menu_texto(w), 'Copiar').trigger()
    assert app.clipboard().text() == 'Olá'
    mm.achar(mm.menu_texto(w), 'Recortar').trigger()
    assert w.text() == ' mundo bonito'
    w.setCursorPosition(len(w.text()))
    mm.achar(mm.menu_texto(w), 'Colar').trigger()
    assert w.text() == ' mundo bonitoOlá', w.text()


@caso('Transformações em QLineEdit: Maiúsculas, Minúsculas, Iniciais Maiúsculas')
def _():
    w = linha('olá MUNDO bonito', sel=(4, 8))
    mm.achar(mm.menu_texto(w), 'Transformações', 'Iniciais Maiúsculas').trigger()
    assert w.text() == 'olá Mundo Bonito' and w.selectedText() == 'Mundo Bo', (w.text(), w.selectedText())
    mm.achar(mm.menu_texto(w), 'Transformações', 'Maiúsculas').trigger()
    assert w.text() == 'olá MUNDO BOnito'
    mm.achar(mm.menu_texto(w), 'Transformações', 'Minúsculas').trigger()
    assert w.text() == 'olá mundo bonito'


@caso('Transformações em QTextEdit e QPlainTextEdit')
def _():
    for cls in (QTextEdit, QPlainTextEdit):
        w = area_texto(cls, 'primeira linha\nsegunda', (0, 8))
        mm.achar(mm.menu_texto(w), 'Transformações', 'Maiúsculas').trigger()
        assert w.toPlainText() == 'PRIMEIRA linha\nsegunda', (cls.__name__, w.toPlainText())


@caso('Pesquisar com Google abre o navegador com a seleção')
def _():
    chamadas.clear()
    mm.achar(mm.menu_texto(linha('café com leite', sel=(0, 14))), 'Pesquisar com Google').trigger()
    assert chamadas == [('xdg-open', 'https://www.google.com/search?q=caf%C3%A9+com+leite')], chamadas


@caso('Fala: usa o spd-say se existir; senão fica desativada')
def _():
    chamadas.clear()
    velho = mm.tem
    try:
        mm.tem = lambda p: False
        m = mm.menu_texto(linha(sel=(0, 3)))
        assert not mm.achar(m, 'Fala', 'Começar a Falar').isEnabled()
        mm.tem = lambda p: True
        m = mm.menu_texto(linha(sel=(0, 3)))
        mm.achar(m, 'Fala', 'Começar a Falar').trigger()
        mm.achar(m, 'Fala', 'Parar de Falar').trigger()
    finally:
        mm.tem = velho
    assert chamadas == [('spd-say', '--', 'Olá'), ('spd-say', '-S')], chamadas


@caso('instalar(): o botão direito num campo mostra o menu do Mac (e respeita menus próprios)')
def _():
    mm.instalar(app)
    mm.instalar(app)   # duas vezes não duplica
    vistos = []
    velho = mm.Menu.mostrar
    mm.Menu.mostrar = lambda self, pos: vistos.append(T(self))
    try:
        w = linha(sel=(0, 3))
        w.show()
        app.sendEvent(w, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), w.mapToGlobal(QPoint(5, 5))))
        p = area_texto(QPlainTextEdit, 'abc', (0, 3))
        p.show()
        app.sendEvent(p.viewport(), QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5)))
        proprio = linha()
        proprio.setContextMenuPolicy(Qt.CustomContextMenu)
        proprio.customContextMenuRequested.connect(lambda _: vistos.append('próprio'))
        proprio.show()
        app.sendEvent(proprio, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5)))
    finally:
        mm.Menu.mostrar = velho
    assert vistos[:2] == [COM_SELECAO, COM_SELECAO], vistos
    assert 'próprio' in vistos and len([v for v in vistos if v != 'próprio']) == 2, vistos


@caso('Ao encerrar (aboutToQuit) o filtro sai do app: nada de filtro Python na faxina do fim (SIGSEGV)')
def _():
    f = mm.instalar(app)
    app.aboutToQuit.emit()
    assert getattr(app, '_macmenu_filtro', None) is None
    vistos = []
    velho = mm.Menu.mostrar
    mm.Menu.mostrar = lambda self, pos: vistos.append(T(self))
    try:
        w = linha(sel=(0, 3))
        w.show()
        app.sendEvent(w, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), w.mapToGlobal(QPoint(5, 5))))
    finally:
        mm.Menu.mostrar = velho
    assert not vistos, 'o filtro continuou instalado depois do aboutToQuit'
    assert mm.instalar(app) is not f and mm.instalar(app) is app._macmenu_filtro   # instalar de novo funciona


@caso('Atalhos no estilo do Mac')
def _():
    for qt, mac in (('Ctrl+C', '⌘C'), ('Ctrl+Shift+N', '⇧⌘N'), ('Ctrl+Alt+V', '⌥⌘V'), ('Ctrl+Backspace', '⌘⌫'),
                    ('Meta+Ctrl+A', '⌃⌘A'), ('F2', 'F2'), ('Ctrl+Shift+.', '⇧⌘.'), ('Ctrl+Up', '⌘↑'), ('', '')):
        assert mm.atalho(qt) == mac, (qt, mm.atalho(qt), mac)


@caso('Menu: item com atalho exibido, sem ícone, separadores sem repetição, etiquetas')
def _():
    m = mm.Menu()
    m.separador()
    a = m.item('Nova Pasta', atalho_='Ctrl+Shift+N')
    m.separador()
    m.separador()
    sub = m.submenu('Ordenar Por')
    sub.item('Nome', marcado=True)
    m.separador()
    cliques = []
    e = m.etiquetas({'Azul'}, lambda nome, ligar: cliques.append((nome, ligar)))
    assert a.text() == 'Nova Pasta\t⇧⌘N' and a.shortcut().isEmpty() and not a.isIconVisibleInMenu()
    assert T(m, True) == ['Nova Pasta', '—', ['Ordenar Por', ['✓Nome']], '—', '[etiquetas]'], T(m, True)
    w = e.defaultWidget()
    w.clicar(4)
    w.clicar(0)
    assert cliques == [('Azul', False), ('Vermelho', True)], cliques
    w.resize(w.sizeHint())
    w.grab()


if __name__ == '__main__':
    filtro = os.environ.get('SO', '')
    ok = falhas = 0
    for nome, f in casos:
        if filtro not in nome:
            continue
        try:
            f()
            print(f'OK    macmenu: {nome}')
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f'FALHA macmenu: {nome}\n        → {e!r}')
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
            falhas += 1
    print(f'== Menus do Mac: {ok}/{ok + falhas} OK')
    sys.exit(1 if falhas else 0)
