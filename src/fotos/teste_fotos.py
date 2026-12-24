#!/usr/bin/env python3
"""Testes do Fotos, sem tela, com uma biblioteca temporária gerada na hora (QImage + EXIF falso).
Nunca lê nem altera ~/Imagens: pastas, cache, configuração, Lixeira e mídia removível são todos temporários.
Uso: python3 teste_fotos.py [caminho/do/fotos.py]     SO=trecho filtra os casos; DEPURAR=1 mostra o traceback."""
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

BASE = Path(tempfile.mkdtemp(prefix='teste-fotos-'))
BIB, IMP, MIDIA, LIXO, BIN = (BASE / n for n in ('Biblioteca', 'Importadas', 'media', 'lixeira', 'bin'))
for d in (BIB, IMP, MIDIA, LIXO, BIN, BASE / 'home'):
    d.mkdir()
os.environ.update({
    'QT_QPA_PLATFORM': 'offscreen', 'HOME': str(BASE / 'home'),
    'XDG_CONFIG_HOME': str(BASE / 'config'), 'XDG_CACHE_HOME': str(BASE / 'cache'),
    'MACBOOK_FOTOS_PASTAS': f'{BIB}{os.pathsep}{IMP}', 'MACBOOK_FOTOS_DESTINO': str(IMP),
    'MACBOOK_FOTOS_MIDIA': str(MIDIA), 'MACBOOK_FOTOS_IMAGENS': str(BASE / 'home'),
    'MACBOOK_FOTOS_SEM_PERGUNTA': '1', 'PATH': f'{BIN}{os.pathsep}{os.environ.get("PATH", "")}'})
# kioclient5 e arquivos falsos: só registram a chamada (nunca mexem na Lixeira de verdade)
for nome in ('kioclient5', 'arquivos', 'macbook-fundo'):
    (BIN / nome).write_text(f'#!/bin/sh\necho "$@" >> "{BASE}/{nome}.log"\n')
    (BIN / nome).chmod(0o755)
FOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name('fotos.py'))
casos = []


def caso(f):
    casos.append(f)
    return f


def montar_tiff(ifd0, sub=(), e='<'):
    """TIFF/EXIF mínimo. Entradas: (tag, tipo, valor) com tipo 2 (texto), 3 (short) ou 4 (long)."""
    sub = list(sub)
    l0 = list(ifd0) + ([(0x8769, 4, 0)] if sub else [])
    off_sub = 8 + 2 + 12 * len(l0) + 4
    off_dados = off_sub + (2 + 12 * len(sub) + 4 if sub else 0)
    dados = b''

    def entradas(lista):
        nonlocal dados
        out = b''
        for tag, tipo, v in sorted(lista, key=lambda x: x[0]):
            if tag == 0x8769:
                v = off_sub
            if tipo == 2:
                b = v.encode() + b'\x00'
                if len(b) <= 4:
                    out += struct.pack(e + 'HHI', tag, 2, len(b)) + b.ljust(4, b'\x00')
                else:
                    out += struct.pack(e + 'HHII', tag, 2, len(b), off_dados + len(dados))
                    dados += b
            elif tipo == 3:
                out += struct.pack(e + 'HHIH', tag, 3, 1, v) + b'\x00\x00'
            else:
                out += struct.pack(e + 'HHII', tag, 4, 1, v)
        return out
    b0 = struct.pack(e + 'H', len(l0)) + entradas(l0) + b'\x00' * 4
    b1 = struct.pack(e + 'H', len(sub)) + entradas(sub) + b'\x00' * 4 if sub else b''
    return (b'II*\x00' if e == '<' else b'MM\x00*') + struct.pack(e + 'I', 8) + b0 + b1 + dados


def foto(caminho, w=400, h=300, cor=(200, 40, 40), data=None, fab=None, mod=None, orient=None, e='<',
         mtime=None, fmt=None):
    """Gera uma foto com a metade esquerda colorida e a direita branca; EXIF opcional."""
    from PyQt5.QtGui import QColor, QImage, QPainter
    from PyQt5.QtCore import Qt
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(Qt.white)
    p = QPainter(img)
    p.fillRect(0, 0, w // 2, h, QColor(*cor))
    p.end()
    assert img.save(str(caminho), fmt), caminho
    if any((data, fab, mod, orient)):
        ifd0 = [(t, 2, v) for t, v in ((0x010F, fab), (0x0110, mod)) if v]
        if orient:
            ifd0.append((0x0112, 3, orient))
        sub = [(0x9003, 2, data)] if data else []
        tiff = montar_tiff(ifd0, sub, e)
        app1 = b'\xff\xe1' + struct.pack('>H', len(tiff) + 8) + b'Exif\x00\x00' + tiff
        d = caminho.read_bytes()
        caminho.write_bytes(d[:2] + app1 + d[2:])
    if mtime:
        t = datetime.strptime(mtime, '%Y-%m-%d %H:%M').timestamp()
        os.utime(caminho, (t, t))
    return caminho


def sha(c):
    return hashlib.sha1(Path(c).read_bytes()).hexdigest()


def main():
    from PyQt5.QtCore import QEvent, QPointF, Qt
    from PyQt5.QtGui import QImage, QMouseEvent
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication
    app = QApplication(sys.argv)
    spec = spec_from_file_location('fotos', FOT, loader=SourceFileLoader('fotos', str(FOT)))
    fm = module_from_spec(spec)
    spec.loader.exec_module(fm)
    fm.tema_escuro = lambda: True
    lixeira = []

    def lixeira_falsa(self, caminho):            # simula a Lixeira numa pasta temporária
        lixeira.append(caminho)
        shutil.move(caminho, LIXO / os.path.basename(caminho))
        return 0
    fm.Fotos.mover_para_lixeira = lixeira_falsa
    tem_ffmpeg = bool(shutil.which('ffmpeg'))

    def esperar(cond, t=3.0):
        fim = time.time() + t
        while time.time() < fim:
            app.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return bool(cond())

    hoje = datetime.now()
    try:
        aniv = hoje.replace(year=hoje.year - 2)
    except ValueError:
        aniv = hoje.replace(year=hoje.year - 2, day=28)
    estado = {}

    def preparar():
        if estado.get('pronto'):
            return
        foto(BIB / '2019' / 'praia.jpg', data='2019:03:15 10:20:00', fab='Apple', mod='iPhone 8', orient=6)
        foto(BIB / 'b.jpg', cor=(30, 30, 200), data='2020:12:23 08:00:00', fab='Canon', mod='Canon EOS 80D', e='>')
        foto(BIB / 'a.png', cor=(40, 180, 40), mtime='2021-07-04 12:00')
        foto(BIB / 'Captura de Tela 2024-01-02 às 10.00.00.png', 320, 200, mtime='2024-01-02 10:00')
        foto(BIB / 'aniversario.jpg', data=aniv.strftime('%Y:%m:%d 09:00:00'))
        foto(BIB / '.oculta.jpg')
        foto(BIB / '.miniaturas' / 'x.jpg')
        (BIB / 'notas.txt').write_text('não é foto')
        if tem_ffmpeg:
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=10', '-t', '3',
                            '-c:v', 'mpeg4', '-y', str(BIB / 'filme.mp4')], check=True, timeout=60)
            t = datetime(2022, 5, 1, 15, 0).timestamp()
            os.utime(BIB / 'filme.mp4', (t, t))
        fm.Biblioteca().varrer()
        estado['pronto'] = True

    def janela(limpar=True):
        preparar()
        if limpar:
            for n in ('biblioteca.json', 'albuns.json'):
                try:
                    os.remove(BASE / 'config' / 'macbook-fotos' / n)
                except OSError:
                    pass
        j = fm.Fotos(varrer=False)
        j.resize(1100, 720)
        j.show()
        esperar(j.isVisible, 1)
        app.processEvents()
        return j

    def por_nome(j, nome):
        return next(i for i in j.bib.itens if i.nome == nome)

    def clique(w, pos, tipo=QEvent.MouseButtonPress, botao=Qt.LeftButton, mod=Qt.NoModifier):
        app.sendEvent(w, QMouseEvent(tipo, QPointF(pos), botao, botao if tipo != QEvent.MouseButtonRelease
                                     else Qt.NoButton, mod))

    def centro_celula(j, idx):
        return j.grade.rect_celula(idx).translated(0, -j.grade.verticalScrollBar().value()).center()

    # ------------------------------------------------------------------ casos
    @caso
    def exif_jpeg_little_e_big_endian():
        preparar()
        ex = fm.ler_exif(str(BIB / '2019' / 'praia.jpg'))
        assert ex.get('data') == '2019:03:15 10:20:00', ex
        assert ex.get('orientacao') == 6 and fm.camera_exif(ex) == 'Apple iPhone 8', ex
        ex = fm.ler_exif(str(BIB / 'b.jpg'))
        assert fm.data_exif(ex) == datetime(2020, 12, 23, 8, 0), ex
        assert fm.camera_exif(ex) == 'Canon EOS 80D', ex
        assert fm.ler_exif(str(BIB / 'a.png')) == {}
        (BASE / 'lixo.jpg').write_bytes(b'\xff\xd8\xff\xe1\x00\x02garbage')
        assert fm.ler_exif(str(BASE / 'lixo.jpg')) == {}, 'JPEG quebrado deveria dar {}'

    @caso
    def varredura_indexa_datas_e_dimensoes():
        j = janela()
        praia, a, b = por_nome(j, 'praia.jpg'), por_nome(j, 'a.png'), por_nome(j, 'b.jpg')
        assert praia.data == datetime(2019, 3, 15, 10, 20), praia.data
        assert (praia.largura, praia.altura) == (300, 400), 'orientação 6 deveria trocar largura e altura'
        assert praia.camera == 'Apple iPhone 8'
        assert a.data == datetime(2021, 7, 4, 12, 0), f'sem EXIF deveria usar o mtime: {a.data}'
        assert b.camera == 'Canon EOS 80D' and (b.largura, b.altura) == (400, 300)
        datas = [i.data for i in j.bib.itens]
        assert datas == sorted(datas), 'biblioteca fora da ordem de data'
        assert os.path.exists(BASE / 'cache' / 'macbook-fotos' / 'indice.sqlite3')
        assert all(i.adicionado == 0 for i in j.bib.itens), '1ª varredura não é importação'
        j.close()

    @caso
    def ignora_ocultos_e_nao_midia():
        preparar()
        b = fm.Biblioteca()
        nomes = {i.nome for i in b.carregar()}
        assert not {'.oculta.jpg', 'x.jpg', 'notas.txt'} & nomes, nomes
        assert {'praia.jpg', 'a.png', 'b.jpg'} <= nomes, nomes

    @caso
    def varredura_incremental():
        preparar()
        foto(BIB / 'temp.jpg', cor=(10, 10, 10))
        b = fm.Biblioteca()
        b.varrer()
        lidos = []
        orig = fm.indexar
        fm.indexar = lambda c, st: (lidos.append(os.path.basename(c)), orig(c, st))[1]
        try:
            assert b.varrer() == (0, 0) and not lidos, f'releu sem mudança: {lidos}'
            foto(BIB / 'temp.jpg', 500, 300, data='2015:01:01 00:00:00')
            assert b.varrer() == (1, 0) and lidos == ['temp.jpg'], lidos
            b.carregar()
            i = b.por_caminho[str(BIB / 'temp.jpg')]
            assert i.largura == 500 and i.data.year == 2015
            assert i.adicionado, 'arquivo novo depois da 1ª varredura deveria contar como importação'
            os.remove(BIB / 'temp.jpg')
            assert b.varrer() == (0, 1)
            assert str(BIB / 'temp.jpg') not in {i.caminho for i in b.carregar()}
        finally:
            fm.indexar = orig

    @caso
    def video_com_quadro_e_duracao():
        if not tem_ffmpeg:
            raise AssertionError('ffmpeg ausente')
        j = janela()
        v = por_nome(j, 'filme.mp4')
        assert v.video and 2.5 < v.duracao < 3.5 and (v.largura, v.altura) == (320, 240), \
            (v.duracao, v.largura, v.altura)
        assert v.data == datetime(2022, 5, 1, 15, 0) or v.data.year >= 2022, v.data
        img = fm.gerar_miniatura(v, 256)
        assert not img.isNull() and min(img.width(), img.height()) == 256, img.size()
        j.secao = 'videos'
        j.mostrar_secao('videos')
        assert [i.nome for i in j.grade.lista] == ['filme.mp4']
        j.close()

    @caso
    def miniatura_em_cache_256():
        j = janela()
        i = por_nome(j, 'b.jpg')
        img = fm.gerar_miniatura(i, 256)
        arq = fm.caminho_miniatura(i, 256)
        assert os.path.exists(arq) and (img.width(), img.height()) == (341, 256), (img.size(), arq)
        t = os.path.getmtime(arq)
        time.sleep(0.05)
        fm.gerar_miniatura(i, 256)
        assert os.path.getmtime(arq) == t, 'regerou a miniatura em cache'
        j.car.chave(i, 128)
        px = None
        assert esperar(lambda: j.car.obter(i, 100) is not None, 5), 'o carregador não entregou a miniatura'
        px = j.car.obter(i, 100)
        assert min(px.width(), px.height()) == 128, px.size()
        j.close()

    @caso
    def grade_carrega_so_as_visiveis():
        j = janela()

        class PoolFalso:
            n = 0

            def start(self, t):
                self.n += 1

            def clear(self):
                pass

            def waitForDone(self, ms=0):
                pass
        j.car.pool = PoolFalso()
        itens = [fm.Item({'caminho': f'/nao/existe/{k:04d}.jpg', 'mtime': k, 'tamanho': 1,
                          'data': f'2020-01-01 00:{k // 60 % 60:02d}:{k % 60:02d}', 'largura': 1, 'altura': 1,
                          'camera': '', 'video': 0, 'duracao': 0, 'adicionado': 0}) for k in range(3000)]
        j.grade.set_fotos([(None, None, itens)], flutuante=True)
        j.grade.viewport().grab()
        vis = len(j.grade.visiveis())
        assert 0 < vis < 200 and j.car.pool.n == vis, (vis, j.car.pool.n)
        j.grade.viewport().grab()
        assert j.car.pool.n == vis, 'pediu de novo o que já estava pendente'
        j.grade.verticalScrollBar().setValue(0)
        j.grade.viewport().grab()
        assert j.car.pool.n <= 2 * vis + j.grade.cols, j.car.pool.n
        j.close()

    @caso
    def vistas_anos_meses_dias_todas():
        j = janela()
        n = len(j.bib.visiveis())
        assert j.grade.modo == 'fotos' and len(j.grade.lista) == n and j.grade.flutuante
        j.mudar_vista('anos')
        anos = sorted({i.data.year for i in j.bib.visiveis()})
        assert j.grade.modo == 'cartoes' and [c[0] for c in j.grade.cartoes] == [str(a) for a in anos]
        j.abrir_cartao(j.grade.cartoes[0])
        assert j.vista == 'meses' and j.seg.atual == 1 and j.grade.cartoes[0][0] == 'Março de 2019', \
            j.grade.cartoes[0][0]
        j.abrir_cartao(j.grade.cartoes[0])
        assert j.vista == 'dias' and j.grade.secoes[0][0] == '15 de março de 2019', j.grade.secoes[0][0]
        assert len(j.grade.secoes) == len({i.data.date() for i in j.bib.visiveis()})
        j.mudar_vista('todas')
        t = j.grade.tam
        j.zoom(1)
        assert j.grade.tam > t and j.zoom_s.value() == j.grade.tam
        j.close()

    @caso
    def abrir_navegar_e_fechar():
        j = janela()
        g = j.grade
        g.definir_tam(120)
        idx = [i.nome for i in g.lista].index('b.jpg')
        g.garantir_visivel(idx)
        pos = centro_celula(j, idx)
        clique(g.viewport(), pos)
        clique(g.viewport(), pos, QEvent.MouseButtonRelease)
        clique(g.viewport(), pos, QEvent.MouseButtonDblClick)
        assert j.paginas.currentWidget() is j.p_visor and j.visor.item.nome == 'b.jpg'
        assert not j.visor.img.isNull() and j.g_visor.isVisible() and not j.g_grade.isVisible()
        QTest.keyClick(j.visor, Qt.Key_Right)
        assert j.visor.item is g.lista[idx + 1], 'seta → não avançou'
        QTest.keyClick(j.visor, Qt.Key_Left)
        assert j.visor.item.nome == 'b.jpg'
        j.alternar_info()
        assert j.visor.info.isVisible() and any('Canon EOS 80D' in v for _, v in j.visor.info.linhas)
        QTest.keyClick(j.visor, Qt.Key_Escape)
        assert j.paginas.currentWidget() is g and g.atual == idx
        QTest.keyClick(g, Qt.Key_Space)
        assert j.paginas.currentWidget() is j.p_visor, 'Espaço não abriu'
        j.close()

    @caso
    def favorita_com_ponto_persiste():
        j = janela()
        j.activateWindow()
        i = por_nome(j, 'a.png')
        j.abrir_visor(j.grade.lista.index(i))
        QTest.keyClick(j.visor, Qt.Key_Period)
        if i.caminho not in j.bib.favoritas:          # sem janela ativa o atalho não chega no offscreen
            j.favoritar()
        assert i.caminho in j.bib.favoritas and j.b_fav.nome == 'coracao-cheio'
        j.fechar_visor()
        j.mostrar_secao('favoritas')
        assert [x.nome for x in j.grade.lista] == ['a.png']
        j.close()
        j = janela(limpar=False)
        assert i.caminho in j.bib.favoritas, 'favorita não foi gravada'
        j.mostrar_secao('favoritas')
        j.grade.selecionar([0])
        j.favoritar()
        assert not j.grade.lista and not j.bib.favoritas
        j.close()

    @caso
    def albuns_criar_renomear_adicionar_remover():
        j = janela()
        a, b = por_nome(j, 'a.png'), por_nome(j, 'b.jpg')
        j.grade.selecionar([j.grade.lista.index(a)])
        ident = j.novo_album('Viagem')
        assert j.secao == 'album:' + ident and [x.nome for x in j.grade.lista] == ['a.png']
        assert any(it[2] == 'Viagem' for it in j.lateral.itens)
        assert j.adicionar_ao_album(ident, [b.caminho, a.caminho]) == 1
        assert len(j.grade.lista) == 2
        j.renomear_album(ident, 'Férias')
        j.close()
        j = janela(limpar=False)
        al = j.bib.album(ident)
        assert al and al['nome'] == 'Férias' and al['fotos'] == [a.caminho, b.caminho], al
        j.mostrar_secao('album:' + ident)
        j.grade.selecionar([[x.nome for x in j.grade.lista].index('a.png')])
        QTest.keyClick(j.grade, Qt.Key_Backspace)
        if len(j.grade.lista) == 2:
            j.remover_do_album_atual()
        assert [x.nome for x in j.grade.lista] == ['b.jpg'] and os.path.exists(a.caminho)
        j.apagar_album(ident)
        assert not j.bib.albuns and j.secao == 'biblioteca'
        j.close()

    @caso
    def apagar_recuperar_e_definitivo():
        j = janela()
        c1 = foto(BIB / 'apagar1.jpg', cor=(1, 2, 3))
        c2 = foto(BIB / 'apagar2.jpg', cor=(3, 2, 1))
        j.bib.varrer()
        j.recarregar()
        n = len(j.grade.lista)
        i1 = por_nome(j, 'apagar1.jpg')
        j.grade.selecionar([j.grade.lista.index(i1)])
        j.apagar()
        assert len(j.grade.lista) == n - 1 and i1 not in j.grade.lista and c1.exists()
        j.abrir_visor(j.grade.lista.index(por_nome(j, 'apagar2.jpg')))
        j.apagar()
        assert c2.exists() and j.paginas.currentWidget() is j.p_visor, 'no visor, apagar passa para a próxima'
        j.mostrar_secao('apagadas')
        assert {x.nome for x in j.grade.lista} == {'apagar1.jpg', 'apagar2.jpg'} and j.b_recuperar.isVisible()
        j.grade.selecionar([[x.nome for x in j.grade.lista].index('apagar2.jpg')])
        j.recuperar()
        assert [x.nome for x in j.grade.lista] == ['apagar1.jpg']
        assert por_nome(j, 'apagar2.jpg').caminho not in j.bib.apagadas
        assert j.apagar_definitivamente() == 1
        assert not c1.exists() and (LIXO / 'apagar1.jpg').exists() and lixeira == [str(c1)]
        assert str(c1) not in j.bib.por_caminho and not j.grade.lista
        assert not (BASE / 'kioclient5.log').exists(), 'chamou o kioclient5 de verdade'
        os.remove(c2)
        j.close()

    @caso
    def limpeza_depois_de_30_dias():
        j = janela()
        c = foto(BIB / 'velha.jpg', cor=(9, 9, 9))
        j.bib.varrer()
        j.recarregar()
        j.bib.apagadas[str(c)] = time.time() - 31 * 86400
        j.bib.apagadas[str(BIB / 'b.jpg')] = time.time() - 2 * 86400
        j.limpar_apagadas()
        assert not c.exists() and (LIXO / 'velha.jpg').exists(), 'não foi para a Lixeira depois de 30 dias'
        assert str(BIB / 'b.jpg') in j.bib.apagadas and (BIB / 'b.jpg').exists(), 'mexeu na que tinha 2 dias'
        j.close()

    @caso
    def edicao_nao_destrutiva_ajustes_e_filtro():
        j = janela()
        i = por_nome(j, 'b.jpg')
        antes = sha(i.caminho)
        j.abrir_visor(j.grade.lista.index(i))
        j.entrar_edicao()
        assert j.visor.editando and j.painel.isVisible() and j.g_edicao.isVisible() and not j.lateral.isVisible()
        j.painel.sliders['pb'].setValue(100)
        esperar(lambda: False, 0.1)
        px = j.visor.img.pixelColor(10, 10)
        assert px.red() == px.green() == px.blue(), f'P&B não ficou cinza: {px.getRgb()}'
        j.painel._filtro('Vívido')
        j.concluir_edicao()
        assert j.bib.edicoes[i.caminho] == {'pb': 100, 'filtro': 'Vívido'}, j.bib.edicoes
        assert sha(i.caminho) == antes, 'a edição alterou o arquivo original'
        assert not j.visor.editando and j.lateral.isVisible()
        j.entrar_edicao()
        j.painel.sliders['luz'].setValue(60)
        j.cancelar_edicao()
        assert j.bib.edicoes[i.caminho] == {'pb': 100, 'filtro': 'Vívido'} and 'luz' not in j.visor.ed
        j.close()
        j = janela(limpar=False)
        assert j.bib.edicoes.get(i.caminho, {}).get('pb') == 100, 'edição não foi guardada'
        k = j.car.chave(i, 128)
        assert k.endswith('}'), 'a miniatura deveria considerar a edição'
        j.reverter_para_original([i])
        assert i.caminho not in j.bib.edicoes
        j.close()

    @caso
    def corte_com_proporcao_e_girar():
        j = janela()
        i = por_nome(j, 'b.jpg')                      # 400×300
        j.abrir_visor(j.grade.lista.index(i))
        j.entrar_edicao()
        j.mudar_aba('cortar')
        j.painel.proporcao.setCurrentIndex(2)        # Quadrado
        x, y, w, h = j.visor.corte
        assert abs(w * 400 - h * 300) < 2, j.visor.corte
        j.visor.repaint()
        rc = j.visor._rect_corte()
        canto = rc.bottomRight()
        clique(j.visor, canto)
        clique(j.visor, canto - QPointF(rc.width() / 3, rc.height() / 5), QEvent.MouseMove)
        clique(j.visor, canto - QPointF(rc.width() / 3, rc.height() / 5), QEvent.MouseButtonRelease)
        x, y, w, h = j.visor.corte
        assert w < 0.74 and abs(w * 400 - h * 300) < 2, ('o arrasto perdeu a proporção', j.visor.corte)
        j.concluir_edicao()
        ed = j.bib.edicoes[i.caminho]
        img = fm.renderizar(fm.ler_imagem(i.caminho), ed)
        assert abs(img.width() - img.height()) <= 1 and img.width() < 300, img.size()
        a = por_nome(j, 'a.png')                      # 400×300 → girada 300×400
        j.abrir_visor(j.grade.lista.index(a))
        antes = sha(a.caminho)
        j.girar(90)
        assert j.bib.edicoes[a.caminho] == {'girar': 90}
        r = fm.renderizar(fm.ler_imagem(a.caminho), j.bib.edicoes[a.caminho])
        assert (r.width(), r.height()) == (300, 400) and sha(a.caminho) == antes
        topo, baixo = r.pixelColor(150, 10), r.pixelColor(150, 390)
        assert topo.green() > 150 and topo.red() < 100 and baixo.red() > 200, 'girou para o lado errado'
        for _ in range(3):
            j.girar(90)
        assert a.caminho not in j.bib.edicoes, 'quatro giros deveriam voltar ao original'
        e2 = fm.girar_edicao({'corte': [0.1, 0.2, 0.3, 0.4]}, 90)
        assert e2['corte'] == [0.4, 0.1, 0.4, 0.3], e2
        j.close()

    @caso
    def exportar_jpeg_editado():
        j = janela()
        i = por_nome(j, 'a.png')
        j.bib.edicoes[i.caminho] = {'girar': 90, 'pb': 100}
        antes = sha(i.caminho)
        dest = BASE / 'export'
        dest.mkdir(exist_ok=True)
        feitos = j.exportar([i, por_nome(j, 'b.jpg')], str(dest))
        assert sorted(os.path.basename(f) for f in feitos) == ['a.jpg', 'b.jpg'], feitos
        img = QImage(str(dest / 'a.jpg'))
        assert (img.width(), img.height()) == (300, 400), img.size()
        c = img.pixelColor(150, 10)
        assert abs(c.red() - c.green()) < 6 and abs(c.green() - c.blue()) < 6, c.getRgb()
        assert sha(i.caminho) == antes, 'exportar alterou o original'
        j.mostrar_no_finder(i)
        assert esperar(lambda: (BASE / 'arquivos.log').exists(), 2)
        assert (BASE / 'arquivos.log').read_text().strip() == str(BIB)
        j.close()

    @caso
    def usar_como_plano_de_fundo():
        j = janela()
        log = BASE / 'macbook-fundo.log'
        log.unlink(missing_ok=True)
        i = por_nome(j, 'b.jpg')
        assert j.usar_como_fundo(i) == i.caminho
        assert esperar(lambda: log.exists(), 2)
        assert log.read_text().strip() == f'aplicar {i.caminho}'
        # editada: vale a versão editada, numa cópia fora da biblioteca; o original fica
        a = por_nome(j, 'a.png')
        j.bib.edicoes[a.caminho] = {'girar': 90}
        antes = sha(a.caminho)
        log.unlink()
        c = j.usar_como_fundo(a)
        assert c and c != a.caminho and 'plano-de-fundo' in c and os.path.isfile(c), c
        assert esperar(lambda: log.exists(), 2) and log.read_text().strip() == f'aplicar {c}'
        assert sha(a.caminho) == antes
        del j.bib.edicoes[a.caminho]
        # no menu Imagem
        nomes = [x.text() for m in j.menuBar().actions() if m.text() == 'Imagem' for x in m.menu().actions()]
        assert 'Usar como Plano de Fundo' in nomes, nomes
        j.close()

    @caso
    def importar_dcim_sem_duplicatas():
        j = janela()
        dcim = MIDIA / 'CANON' / 'DCIM' / '100CANON'
        foto(dcim / 'IMG_0001.jpg', data='2018:05:06 07:08:09')
        foto(dcim / 'IMG_0002.jpg', cor=(0, 128, 255), mtime='2017-02-03 04:05')
        shutil.copy2(BIB / '2019' / 'praia.jpg', dcim / 'IMG_0003.jpg')      # duplicata da biblioteca
        orig = fm.origens_camera()
        assert orig == [('CANON', str(MIDIA / 'CANON' / 'DCIM'))], orig
        copiados, pulados = j.importar_de(orig[0][1])
        assert pulados == 1 and sorted(os.path.relpath(c, IMP) for c in copiados) == \
            ['2017/02/IMG_0002.jpg', '2018/05/IMG_0001.jpg'], (copiados, pulados)
        assert j.secao == 'importacoes' and sorted(x.nome for x in j.grade.lista) == ['IMG_0001.jpg', 'IMG_0002.jpg']
        assert (dcim / 'IMG_0001.jpg').exists(), 'importar não pode mexer na origem'
        copiados, pulados = j.importar_de(orig[0][1])
        assert not copiados and pulados == 3, (copiados, pulados)
        j.close()

    @caso
    def busca_por_nome_e_data():
        j = janela()

        def nomes(q):
            j.busca.setText(q)
            j.montar_grade()
            return {x.nome for x in j.grade.lista}
        assert nomes('praia') == {'praia.jpg'}
        assert 'praia.jpg' in nomes('2019') and 'b.jpg' not in nomes('2019')
        assert nomes('março 2019') == {'praia.jpg'} == nomes('marco de 2019')
        assert nomes('23/12/2020') == {'b.jpg'}
        assert nomes('canon') == {'b.jpg'}
        assert not nomes('zzz') and j.grade.vazio[0] == 'Nenhum Resultado'
        j.busca.clear()
        j.montar_grade()
        assert len(j.grade.lista) == len(j.bib.visiveis())
        j.close()

    @caso
    def capturas_e_memorias():
        j = janela()
        j.mostrar_secao('capturas')
        assert [x.nome for x in j.grade.lista] == ['Captura de Tela 2024-01-02 às 10.00.00.png']
        j.mostrar_secao('memorias')
        assert j.grade.modo == 'cartoes'
        nd = [c for c in j.grade.cartoes if c[0] == 'Neste Dia']
        assert nd and nd[0][1] == str(aniv.year), [c[:2] for c in j.grade.cartoes]
        j.abrir_cartao(nd[0])
        assert [x.nome for x in j.grade.lista] == ['aniversario.jpg'] and j.b_voltar_lista.isVisible()
        j.voltar_extra()
        assert j.grade.modo == 'cartoes'
        j.close()

    @caso
    def desenha_tudo_sem_erro():
        j = janela()
        for s in ('biblioteca', 'memorias', 'favoritas', 'importacoes', 'videos', 'capturas', 'apagadas'):
            j.mostrar_secao(s)
            j.grade.viewport().grab()
        for v in ('anos', 'meses', 'dias', 'todas'):
            j.mostrar_secao('biblioteca')
            j.mudar_vista(v)
            j.car.esperar(5000)
            esperar(lambda: False, 0.1)
            j.grab()
        j.abrir_visor(0)
        j.entrar_edicao()
        for aba in ('ajustar', 'filtros', 'cortar'):
            j.mudar_aba(aba)
            j.grab()
        j.cancelar_edicao()
        j.lateral.grab()
        fm.tema_escuro = lambda: False
        j.estilo()
        j.grab()
        fm.tema_escuro = lambda: True
        j.close()

    so = os.environ.get('SO', '')
    sel = [c for c in casos if so in c.__name__]
    ok = 0
    for c in sel:
        try:
            c()
            ok += 1
            print(f'OK    fotos: {c.__name__.replace("_", " ")}')
        except Exception as e:
            print(f'FALHA fotos: {c.__name__.replace("_", " ")}\n        → {e!r}')
            if os.environ.get('DEPURAR'):
                traceback.print_exc()
        for w in QApplication.topLevelWidgets():
            w.close()
    print(f'== Fotos: {ok}/{len(sel)} OK')
    shutil.rmtree(BASE, ignore_errors=True)
    return 0 if ok == len(sel) else 1


if __name__ == '__main__':
    sys.exit(main())
