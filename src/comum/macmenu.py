"""Menus no estilo do macOS para os apps PyQt5 do projeto.

- `instalar(app)`: troca o menu do botão direito de QLineEdit, QTextEdit e QPlainTextEdit
  pelo menu de texto do macOS (Pesquisar com Google, Recortar/Copiar/Colar, Transformações, Fala).
- `Menu`: QMenu sem ícones, com o atalho no estilo do Mac (⇧⌘N) e a fileira de etiquetas coloridas.
- `atalho()`: converte "Ctrl+Shift+N" em "⇧⌘N" (o keyd entrega Cmd como Ctrl).
- `textos(menu)`: a estrutura de um menu em listas, para os testes.
- `menu_compartilhar()`: o submenu Compartilhar ▸ AirDrop/Aparelhos por Perto (Tossbox) e e-mail.

Instalado em /usr/local/lib/python3/dist-packages/macmenu.py; os apps o importam se existir.
"""
import os
import re
import shutil
from urllib.parse import quote_plus

from PyQt5.QtCore import QEvent, QObject, QPointF, QProcess, QRectF, QSize, Qt, QTimer
from PyQt5.QtGui import QColor, QCursor, QKeySequence, QPainter, QPen, QTextCursor
from PyQt5.QtWidgets import (QAction, QApplication, QLineEdit, QMenu, QPlainTextEdit, QTextEdit, QWidget,
                             QWidgetAction)

__version__ = '1.0'

# Ordem e símbolos do macOS: ⌃ ⌥ ⇧ ⌘ e depois a tecla
_MODS = (('Meta', '⌃'), ('Alt', '⌥'), ('Shift', '⇧'), ('Ctrl', '⌘'))
_TECLAS = {'Backspace': '⌫', 'Del': '⌦', 'Delete': '⌦', 'Return': '↩', 'Enter': '⌤', 'Up': '↑', 'Down': '↓',
           'Left': '←', 'Right': '→', 'Esc': '⎋', 'Escape': '⎋', 'Tab': '⇥', 'Space': 'Espaço', 'PgUp': '⇞',
           'PgDown': '⇟', 'Home': '↖', 'End': '↘'}

# Etiquetas do Finder: nome gravado no arquivo (user.xdg.tags, o mesmo do Dolphin/Baloo) e a cor
ETIQUETAS = [('Vermelho', '#FF453A'), ('Laranja', '#FF9F0A'), ('Amarelo', '#FFD60A'), ('Verde', '#32D74B'),
             ('Azul', '#0A84FF'), ('Roxo', '#BF5AF2'), ('Cinza', '#98989D')]
COR_ETIQUETA = dict(ETIQUETAS)


def executar(*args):
    """Programa externo, desacoplado (os testes trocam esta função)."""
    r = QProcess.startDetached(args[0], list(args[1:]))
    return r[0] if isinstance(r, tuple) else r


def tem(programa):
    return shutil.which(programa) is not None


def nome_marca(chave, padrao):
    """Nome da marca ativa (comum/marca.py, se instalado): 'AirDrop' ou 'Aparelhos por Perto'."""
    try:
        import marca
        return marca.nome(chave, padrao)
    except Exception:
        return padrao


def menu_compartilhar(menu, caminhos, por_perto, email):
    """Submenu "Compartilhar" do Finder e da Mesa: AirDrop/Aparelhos por Perto (Tossbox, arquivos e pastas) e o
    e-mail (só arquivos). por_perto(caminhos) e email(caminhos) fazem o envio (cada app com o seu executar)."""
    sub = menu.submenu('Compartilhar', ativo=bool(caminhos))
    existem = bool(caminhos) and all(os.path.exists(c) for c in caminhos)
    tossbox = tem('macbook-compartilhar')
    sub.item(nome_marca('compartilhar.item', 'Aparelhos por Perto'), lambda: por_perto(caminhos),
             ativo=existem and tossbox, dica=None if tossbox else 'O Tossbox não está instalado.')
    arquivos = existem and all(os.path.isfile(c) for c in caminhos)
    sub.item(nome_marca('mail', 'Correio'), lambda: email(caminhos), ativo=arquivos and tem('xdg-email'),
             dica=None if arquivos else 'Só arquivos podem ser enviados por e-mail.')
    return sub


def atalho(seq):
    """'Ctrl+Shift+N' (ou QKeySequence) → '⇧⌘N'. Só a primeira combinação."""
    if isinstance(seq, QKeySequence):
        seq = seq.toString(QKeySequence.PortableText)
    seq = (seq or '').split(',')[0].strip()
    if not seq:
        return ''
    partes = seq.split('+')
    tecla = partes[-1] or '+'           # "Ctrl++"
    mods = set(partes[:-1]) if partes[-1] else set(partes[:-2])
    r = ''.join(s for m, s in _MODS if m in mods)
    return r + _TECLAS.get(tecla, tecla.upper() if len(tecla) == 1 else tecla)


# ---------------------------------------------------------------- menus

class Etiquetas(QWidget):
    """A fileira de 7 bolinhas coloridas do Finder. `marcadas`: nomes que todos os itens têm."""
    LADO, PASSO = 14, 22

    def __init__(self, marcadas, ao_clicar, menu):
        super().__init__()
        self.marcadas, self.ao_clicar, self.menu, self.sob = set(marcadas), ao_clicar, menu, -1
        self.setMouseTracking(True)
        self.setFixedSize(QSize(14 + self.PASSO * len(ETIQUETAS), 26))

    def _qual(self, x):
        n = int((x - 14 + (self.PASSO - self.LADO) / 2) // self.PASSO)
        return n if 0 <= n < len(ETIQUETAS) else -1

    def mouseMoveEvent(self, e):
        n = self._qual(e.pos().x())
        if n != self.sob:
            self.sob = n
            self.setToolTip(ETIQUETAS[n][0] if n >= 0 else '')
            self.update()

    def leaveEvent(self, _):
        self.sob = -1
        self.update()

    def clicar(self, n):
        nome = ETIQUETAS[n][0]
        if self.menu:
            self.menu.close()
        self.ao_clicar(nome, nome not in self.marcadas)   # (nome, ligar)

    def mouseReleaseEvent(self, e):
        n = self._qual(e.pos().x())
        if n >= 0:
            self.clicar(n)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        texto = self.palette().text().color()
        for n, (nome, cor) in enumerate(ETIQUETAS):
            x, y = 14 + n * self.PASSO, (self.height() - self.LADO) / 2
            r = QRectF(x, y, self.LADO, self.LADO)
            if n == self.sob:
                r.adjust(-2, -2, 2, 2)
            p.setPen(QPen(QColor(0, 0, 0, 60), 0.8))
            p.setBrush(QColor(cor))
            p.drawEllipse(r)
            if nome in self.marcadas or n == self.sob:
                p.setPen(QPen(QColor('white') if nome in self.marcadas else texto, 1.6))
                c = r.center()
                L = lambda x1, y1, x2, y2: p.drawLine(QPointF(c.x() + x1, c.y() + y1), QPointF(c.x() + x2, c.y() + y2))  # noqa: E731
                if nome in self.marcadas and n == self.sob:      # sob o ponteiro: tirar (×)
                    L(-3, -3, 3, 3)
                    L(-3, 3, 3, -3)
                elif nome in self.marcadas:                        # tem: ✓
                    L(-3, 0, -1, 2.5)
                    L(-1, 2.5, 3.5, -2.5)
                else:                                              # pôr: +
                    L(-3, 0, 3, 0)
                    L(0, -3, 0, 3)


TEMPO_MENU_ESQUECIDO_MS = 30_000


class Menu(QMenu):
    """QMenu no estilo do Mac: sem ícones e com o atalho como ⇧⌘N (só exibido, não registrado)."""

    def __init__(self, titulo='', pai=None):
        super().__init__(titulo, pai)
        self.setToolTipsVisible(True)

    def item(self, texto, fn=None, atalho_=None, ativo=True, marcado=None, dica=None):
        x = QAction(texto + (f'\t{atalho(atalho_)}' if atalho_ else ''), self)
        x.setIconVisibleInMenu(False)
        if marcado:  # só o marcado tem a coluna do ✓; no Mac o desmarcado não mostra caixa
            x.setCheckable(True)
            x.setChecked(True)
        x.setEnabled(bool(ativo))
        if dica:
            x.setToolTip(dica)
        if fn:
            x.triggered.connect(lambda *_: fn())
        self.addAction(x)
        return x

    def submenu(self, texto, ativo=True):
        m = Menu(texto, self)
        m.menuAction().setIconVisibleInMenu(False)
        m.setEnabled(bool(ativo))
        self.addMenu(m)
        return m

    def separador(self):
        # Não começa nem repete separadores (mais fácil de montar por partes)
        acs = self.actions()
        if acs and not acs[-1].isSeparator():
            self.addSeparator()

    def etiquetas(self, marcadas, ao_clicar):
        w = QWidgetAction(self)
        w.setDefaultWidget(Etiquetas(marcadas, ao_clicar, self))
        w.setText('[etiquetas]')
        self.addAction(w)
        return w

    def mostrar(self, pos):
        while self.actions() and self.actions()[-1].isSeparator():
            self.removeAction(self.actions()[-1])
        # Rede de segurança: se o menu não conseguir pegar o mouse (outro programa segurando o ponteiro), o
        # clique fora não o fecha e ele fica preso na tela. Fecha sozinho depois de TEMPO_MENU_ESQUECIDO_MS
        # sem o cursor passar por ele ou pelos submenus.
        fora = [0]
        vigia = QTimer(self)

        def conferir():
            menus = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()]
            if any(m.geometry().contains(QCursor.pos()) for m in menus):
                fora[0] = 0
                return
            fora[0] += 1
            if fora[0] * vigia.interval() >= TEMPO_MENU_ESQUECIDO_MS:
                for m in reversed(menus):
                    m.close()
        vigia.timeout.connect(conferir)
        vigia.start(250)
        try:
            return self.exec_(pos)
        finally:
            vigia.stop()


def sem_icones(menu):
    """Tira os ícones de um QMenu já montado (e dos submenus)."""
    for a in menu.actions():
        a.setIconVisibleInMenu(False)
        if a.menu():
            sem_icones(a.menu())


def textos(menu, com_estado=False):
    """['Abrir', ['Abrir com', [...]], '—', ...]; com_estado marca desativados com '(x)' e marcados com '✓'."""
    r = []
    for a in menu.actions():
        if a.isSeparator():
            r.append('—')
            continue
        t = a.text().split('\t')[0]
        if com_estado:
            t = ('✓' if a.isChecked() else '') + t + ('' if a.isEnabled() else ' (x)')
        r.append([t, textos(a.menu(), com_estado)] if a.menu() else t)
    while r and r[-1] == '—':
        r.pop()
    return r


def achar(menu, *caminho):
    """A QAction pelo texto (e submenus): achar(m, 'Abrir com', 'Outro…')."""
    for a in menu.actions():
        if a.text().split('\t')[0] == caminho[0]:
            return a if len(caminho) == 1 else achar(a.menu(), *caminho[1:])
    return None


# ---------------------------------------------------------------- menu de texto

def iniciais(t):
    return re.sub(r'\w+', lambda m: m.group(0)[:1].upper() + m.group(0)[1:].lower(), t)


class _Campo:
    """Interface única para QLineEdit, QTextEdit e QPlainTextEdit."""

    def __init__(self, w):
        self.w = w
        self.linha = isinstance(w, QLineEdit)

    def so_leitura(self):
        return self.w.isReadOnly()

    def senha(self):
        return self.linha and self.w.echoMode() != QLineEdit.Normal

    def selecionado(self):
        if self.linha:
            return self.w.selectedText()
        return self.w.textCursor().selectedText().replace('\u2029', '\n')

    def trocar_selecao(self, texto):
        if self.linha:
            ini = self.w.selectionStart()
            self.w.insert(texto)
            self.w.setSelection(ini, len(texto))
        else:
            c = self.w.textCursor()
            ini = c.selectionStart()
            c.insertText(texto)
            c.setPosition(ini)
            c.setPosition(ini + len(texto), QTextCursor.KeepAnchor)
            self.w.setTextCursor(c)

    def tem_texto(self):
        return bool(self.w.text() if self.linha else self.w.toPlainText())


def _pode_colar():
    m = QApplication.clipboard().mimeData()
    return bool(m and (m.hasText() or m.hasUrls()))


def pesquisar_google(texto):
    return executar('xdg-open', 'https://www.google.com/search?q=' + quote_plus(texto.strip()))


def falar(texto):
    return executar('spd-say', '--', texto)


def parar_fala():
    return executar('spd-say', '-S')


def menu_texto(w, pai=None):
    """O menu do Mac para um campo de texto (sem mostrar)."""
    c = _Campo(w)
    sel = c.selecionado()
    m = Menu('', pai or w)
    if c.so_leitura():
        if sel:
            m.item('Pesquisar com Google', lambda: pesquisar_google(sel))
            m.separador()
        m.item('Copiar', w.copy, ativo=bool(sel))
        return m
    if c.senha():
        m.item('Colar', w.paste, ativo=_pode_colar())
        m.separador()
        m.item('Selecionar Tudo', w.selectAll, ativo=c.tem_texto())
        return m
    if not sel:
        m.item('Colar', w.paste, ativo=_pode_colar())
        m.separador()
        m.item('Selecionar Tudo', w.selectAll, ativo=c.tem_texto())
        return m
    m.item('Pesquisar com Google', lambda: pesquisar_google(sel))
    m.separador()
    m.item('Recortar', w.cut)
    m.item('Copiar', w.copy)
    m.item('Colar', w.paste, ativo=_pode_colar())
    m.separador()
    t = m.submenu('Transformações')
    t.item('Maiúsculas', lambda: c.trocar_selecao(sel.upper()))
    t.item('Minúsculas', lambda: c.trocar_selecao(sel.lower()))
    t.item('Iniciais Maiúsculas', lambda: c.trocar_selecao(iniciais(sel)))
    m.separador()
    f = m.submenu('Fala')
    voz = tem('spd-say')
    f.item('Começar a Falar', lambda: falar(sel), ativo=voz,
           dica=None if voz else 'Instale o speech-dispatcher para usar a fala.')
    f.item('Parar de Falar', parar_fala, ativo=voz)
    return m


def _campo_do_evento(o):
    if isinstance(o, QLineEdit):
        return o
    pai = o.parent() if isinstance(o, QWidget) else None
    if isinstance(pai, (QTextEdit, QPlainTextEdit)) and o is pai.viewport():
        return pai
    return None


class _Filtro(QObject):
    def eventFilter(self, o, e):
        if e.type() != QEvent.ContextMenu:
            return False
        w = _campo_do_evento(o)
        if w is None or w.contextMenuPolicy() != Qt.DefaultContextMenu:
            return False
        # O botão direito fora da seleção põe o cursor ali, como no Mac
        if not isinstance(w, QLineEdit) and not w.textCursor().hasSelection():
            w.setTextCursor(w.cursorForPosition(w.viewport().mapFrom(o, e.pos())))
        m = menu_texto(w)
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.mostrar(e.globalPos())
        return True


def desinstalar(app=None):
    """Tira o filtro do app. Chamado sozinho no aboutToQuit: um eventFilter em Python instalado no QApplication
    continua recebendo eventos enquanto o Python desmonta os objetos no fim do processo, e o PyQt cai (SIGSEGV em
    sip_api_get_address) ao procurar o método de um objeto Python que já se foi."""
    app = app or QApplication.instance()
    f = getattr(app, '_macmenu_filtro', None) if app is not None else None
    if f is not None:
        app.removeEventFilter(f)
        app._macmenu_filtro = None


def instalar(app=None):
    """Menu de texto do Mac em todos os campos do app. Pode ser chamado mais de uma vez."""
    app = app or QApplication.instance()
    if getattr(app, '_macmenu_filtro', None) is None:
        app._macmenu_filtro = _Filtro(app)
        app.installEventFilter(app._macmenu_filtro)
        if not getattr(app, '_macmenu_saida', False):
            app._macmenu_saida = True
            app.aboutToQuit.connect(lambda: desinstalar(app))
    return app._macmenu_filtro
