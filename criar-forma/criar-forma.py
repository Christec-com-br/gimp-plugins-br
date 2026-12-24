#!/usr/bin/env python3
# Criar forma geométrica — plugin para GIMP 3.
#
# Formas > Criar forma...
# Desenha a forma escolhida na área da seleção atual (ou centralizada, se não
# houver seleção), numa camada própria, com bordas suavizadas.
#
# Licença: GPL v3 ou posterior.

import json
import math
import sys

import gi
gi.require_version('Gimp', '3.0')
from gi.repository import Gimp
gi.require_version('GimpUi', '3.0')
from gi.repository import GimpUi
gi.require_version('Gegl', '0.4')
from gi.repository import Gegl
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk
from gi.repository import GObject
from gi.repository import GLib

PROC = 'python-fu-criar-forma'
PROC_REFAZER = 'python-fu-refazer-forma'


# ---------------------------------------------------------------------------
# Geradores de pontos. Cada um recebe (largura, altura, parametros) em pixels
# e devolve os vértices do polígono, com origem no canto da caixa da forma.
# ---------------------------------------------------------------------------

def normalizar(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, y0 = min(xs), min(ys)
    lw, lh = max(xs) - x0, max(ys) - y0
    return [((x - x0) / lw, (y - y0) / lh) for x, y in pts]


def fixo(pts):
    """Forma definida numa caixa 1×1, esticada para a caixa real."""
    return lambda w, h, p: [(x * w, y * h) for x, y in pts]


def regular(n, giro=-90.0):
    pts = []
    for k in range(n):
        a = math.radians(giro + 360.0 * k / n)
        pts.append((math.cos(a), math.sin(a)))
    return fixo(normalizar(pts))


def estrela(pontas, razao, giro=-90.0):
    pts = []
    for k in range(2 * pontas):
        raio = 1.0 if k % 2 == 0 else razao
        a = math.radians(giro + 180.0 * k / pontas)
        pts.append((raio * math.cos(a), raio * math.sin(a)))
    return fixo(normalizar(pts))


def arco(cx, cy, rx, ry, a0, a1, n=16):
    pts = []
    for i in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * i / n)
        pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return pts


def espelhar_x(f):
    return lambda w, h, p: [(w - x, y) for x, y in f(w, h, p)]


def espelhar_y(f):
    return lambda w, h, p: [(x, h - y) for x, y in f(w, h, p)]


def transpor(f):
    return lambda w, h, p: [(y, x) for x, y in f(h, w, p)]


def seta_direita(w, h, p):
    cab = min(w * 0.5, h * 0.6)
    e = h * 0.3
    return [(0, e), (w - cab, e), (w - cab, 0), (w, h / 2.0),
            (w - cab, h), (w - cab, h - e), (0, h - e)]


def seta_dupla(w, h, p):
    cab = min(w * 0.35, h * 0.6)
    e = h * 0.3
    return [(0, h / 2.0), (cab, 0), (cab, e), (w - cab, e), (w - cab, 0), (w, h / 2.0),
            (w - cab, h), (w - cab, h - e), (cab, h - e), (cab, h)]


def cruz(w, h, p):
    t = min(w, h) / 3.0
    x0, x1 = (w - t) / 2.0, (w + t) / 2.0
    y0, y1 = (h - t) / 2.0, (h + t) / 2.0
    return [(x0, 0), (x1, 0), (x1, y0), (w, y0), (w, y1), (x1, y1),
            (x1, h), (x0, h), (x0, y1), (0, y1), (0, y0), (x0, y0)]


def coracao():
    pts = []
    for i in range(160):
        t = 2 * math.pi * i / 160
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((x, y))
    return fixo(normalizar(pts))


def semicirculo():
    return fixo(normalizar(arco(0, 0, 1, 1, 180, 360, 64)))


def gota():
    # ponta em cima, base redonda
    pts = [(0.0, -2.2)] + arco(0, 0, 1, 1, -27, 207, 64)
    return fixo(normalizar(pts))


def lua():
    fora = arco(0, 0, 1, 1, 74.04, 285.96, 64)
    dentro = arco(0.55, 0, 1, 1, 254.04, 105.96, 64)   # volta pelo arco interno
    return fixo(normalizar(fora + dentro[1:-1]))


def balao(w, h, p):
    ch = h * 0.75                                  # altura do corpo
    r = max(0.0, min(float(p['raio']), w / 2.0 - 1, ch / 2.0 - 1))
    xa = r + 0.10 * (w - 2 * r)
    xb = r + 0.35 * (w - 2 * r)
    pts = []
    pts += arco(w - r, r, r, r, -90, 0)
    pts += arco(w - r, ch - r, r, r, 0, 90)
    pts += [(xb, ch), (max(0.0, xa - 0.08 * w), h), (xa, ch)]
    pts += arco(r, ch - r, r, r, 90, 180)
    pts += arco(r, r, r, r, 180, 270)
    return pts


def elipses(lista):
    """Forma feita da união de elipses (cx, cy, rx, ry), ajustada à caixa 1×1."""
    x0 = min(cx - rx for cx, cy, rx, ry in lista)
    x1 = max(cx + rx for cx, cy, rx, ry in lista)
    y0 = min(cy - ry for cx, cy, rx, ry in lista)
    y1 = max(cy + ry for cx, cy, rx, ry in lista)
    lw, lh = x1 - x0, y1 - y0
    return [((cx - x0) / lw, (cy - y0) / lh, rx / lw, ry / lh) for cx, cy, rx, ry in lista]


BALAO_PENSAMENTO = elipses([
    # nuvem
    (0.50, 0.38, 0.36, 0.26),
    (0.25, 0.42, 0.22, 0.20), (0.75, 0.42, 0.22, 0.20),
    (0.36, 0.22, 0.20, 0.18), (0.62, 0.20, 0.22, 0.18),
    (0.38, 0.58, 0.22, 0.16), (0.64, 0.58, 0.22, 0.16),
    # bolinhas
    (0.25, 0.83, 0.075, 0.06), (0.13, 0.94, 0.045, 0.036),
])


def linha_horizontal(w, h, p):
    m = max(1.0, float(p['esp'])) / 2.0
    cy = h / 2.0
    return [(0, cy - m), (w, cy - m), (w, cy + m), (0, cy + m)]


def _cabeca(w, p):
    """Comprimento e meia-largura da ponta da seta, proporcionais à espessura."""
    esp = max(1.0, float(p['esp']))
    return min(max(esp * 4.5, 12.0), w * 0.6), max(esp * 2.2, 6.0)


def linha_seta_direita(w, h, p):
    m = max(1.0, float(p['esp'])) / 2.0
    cy = h / 2.0
    comp, meia = _cabeca(w, p)
    return [(0, cy - m), (w - comp, cy - m), (w - comp, cy - meia), (w, cy),
            (w - comp, cy + meia), (w - comp, cy + m), (0, cy + m)]


def linha_seta_dupla(w, h, p):
    m = max(1.0, float(p['esp'])) / 2.0
    cy = h / 2.0
    comp, meia = _cabeca(w, p)
    comp = min(comp, w * 0.4)
    return [(0, cy), (comp, cy - meia), (comp, cy - m), (w - comp, cy - m), (w - comp, cy - meia),
            (w, cy), (w - comp, cy + meia), (w - comp, cy + m), (comp, cy + m), (comp, cy + meia)]


def linha_descendo(w, h, p):
    comp = math.hypot(w, h)
    nx, ny = -h / comp, w / comp
    m = max(1.0, float(p['esp'])) / 2.0
    return [(nx * m, ny * m), (w + nx * m, h + ny * m), (w - nx * m, h - ny * m), (-nx * m, -ny * m)]


# (id, nome no menu, tipo, gerador)
FORMAS = [
    ('retangulo', 'Retângulo / quadrado', 'ret', None),
    ('retangulo-arredondado', 'Retângulo arredondado', 'ret-arred', None),
    ('elipse', 'Elipse / círculo', 'elipse', None),
    ('semicirculo', 'Semicírculo', 'poli', semicirculo()),
    ('triangulo', 'Triângulo', 'poli', fixo([(0.5, 0), (1, 1), (0, 1)])),
    ('triangulo-retangulo', 'Triângulo retângulo', 'poli', fixo([(0, 0), (1, 1), (0, 1)])),
    ('triangulo-invertido', 'Triângulo invertido', 'poli', fixo([(0, 0), (1, 0), (0.5, 1)])),
    ('losango', 'Losango', 'poli', fixo([(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)])),
    ('trapezio', 'Trapézio', 'poli', fixo([(0.2, 0), (0.8, 0), (1, 1), (0, 1)])),
    ('paralelogramo', 'Paralelogramo', 'poli', fixo([(0.25, 0), (1, 0), (0.75, 1), (0, 1)])),
    ('pentagono', 'Pentágono', 'poli', regular(5)),
    ('hexagono', 'Hexágono', 'poli', regular(6, 0.0)),
    ('heptagono', 'Heptágono', 'poli', regular(7)),
    ('octogono', 'Octógono', 'poli', regular(8, -67.5)),
    ('decagono', 'Decágono', 'poli', regular(10)),
    ('estrela-4', 'Estrela de 4 pontas', 'poli', estrela(4, 0.38)),
    ('estrela-5', 'Estrela de 5 pontas', 'poli', estrela(5, 0.382)),
    ('estrela-6', 'Estrela de 6 pontas', 'poli', estrela(6, 0.577)),
    ('estrela-8', 'Estrela de 8 pontas', 'poli', estrela(8, 0.541)),
    ('selo', 'Selo / explosão', 'poli', estrela(16, 0.8)),
    ('seta-direita', 'Seta para a direita', 'poli', seta_direita),
    ('seta-esquerda', 'Seta para a esquerda', 'poli', espelhar_x(seta_direita)),
    ('seta-cima', 'Seta para cima', 'poli', espelhar_y(transpor(seta_direita))),
    ('seta-baixo', 'Seta para baixo', 'poli', transpor(seta_direita)),
    ('seta-dupla', 'Seta dupla horizontal', 'poli', seta_dupla),
    ('seta-dupla-vertical', 'Seta dupla vertical', 'poli', transpor(seta_dupla)),
    ('divisa', 'Divisa (chevron)', 'poli', fixo([(0, 0), (0.5, 0), (1, 0.5), (0.5, 1), (0, 1), (0.5, 0.5)])),
    ('cruz', 'Cruz / mais', 'poli', cruz),
    ('xis', 'Xis', 'poli', fixo([(0.2, 0), (0.5, 0.3), (0.8, 0), (1, 0.2), (0.7, 0.5), (1, 0.8),
                                 (0.8, 1), (0.5, 0.7), (0.2, 1), (0, 0.8), (0.3, 0.5), (0, 0.2)])),
    ('visto', 'Visto (check)', 'poli', fixo([(0, 0.55), (0.16, 0.39), (0.38, 0.61), (0.84, 0.1),
                                             (1, 0.26), (0.38, 0.93)])),
    ('coracao', 'Coração', 'poli', coracao()),
    ('gota', 'Gota', 'poli', gota()),
    ('lua', 'Lua crescente', 'poli', lua()),
    ('raio', 'Raio', 'poli', fixo([(0.55, 0), (0.1, 0.55), (0.45, 0.55), (0.3, 1),
                                   (0.9, 0.4), (0.55, 0.4), (0.8, 0)])),
    ('balao', 'Balão de fala', 'poli', balao),
    ('balao-pensamento', 'Balão de pensamento', 'elipses', BALAO_PENSAMENTO),
    ('linha-horizontal', 'Linha horizontal', 'linha', linha_horizontal),
    ('linha-vertical', 'Linha vertical', 'linha', transpor(linha_horizontal)),
    ('linha-descendo', 'Linha diagonal \\', 'linha', linha_descendo),
    ('linha-subindo', 'Linha diagonal /', 'linha', espelhar_x(linha_descendo)),
    ('linha-seta-direita', 'Linha com seta (direita)', 'linha', linha_seta_direita),
    ('linha-seta-esquerda', 'Linha com seta (esquerda)', 'linha', espelhar_x(linha_seta_direita)),
    ('linha-seta-cima', 'Linha com seta (cima)', 'linha', espelhar_y(transpor(linha_seta_direita))),
    ('linha-seta-baixo', 'Linha com seta (baixo)', 'linha', transpor(linha_seta_direita)),
    ('linha-seta-dupla', 'Linha com seta (dois lados)', 'linha', linha_seta_dupla),
]
POR_ID = {f[0]: f for f in FORMAS}


# ---------------------------------------------------------------------------
# Geometria da borda
# ---------------------------------------------------------------------------

def limpar(pts):
    """Tira pontos repetidos em sequência."""
    saida = []
    for pt in pts:
        if not saida or math.hypot(pt[0] - saida[-1][0], pt[1] - saida[-1][1]) > 1e-6:
            saida.append(pt)
    if len(saida) > 1 and math.hypot(saida[0][0] - saida[-1][0], saida[0][1] - saida[-1][1]) <= 1e-6:
        saida.pop()
    return saida


def recuar_poligono(pontos, d):
    """Desloca cada lado do polígono para dentro em d pixels.
    Devolve None quando a borda é grossa demais para sobrar um interior."""
    n = len(pontos)
    area = sum(pontos[i][0] * pontos[(i + 1) % n][1] - pontos[(i + 1) % n][0] * pontos[i][1]
               for i in range(n))
    sinal = 1.0 if area > 0 else -1.0
    retas = []
    for i in range(n):
        (x1, y1), (x2, y2) = pontos[i], pontos[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        comp = math.hypot(dx, dy)
        nx, ny = -dy / comp * sinal, dx / comp * sinal   # normal apontando para dentro
        retas.append((x1 + nx * d, y1 + ny * d, dx, dy))
    novos = []
    for i in range(n):
        ax, ay, adx, ady = retas[i - 1]
        bx, by, bdx, bdy = retas[i]
        det = adx * bdy - ady * bdx
        if abs(det) < 1e-9:                               # lados alinhados
            novos.append((bx, by))
        else:
            t = ((bx - ax) * bdy - (by - ay) * bdx) / det
            novos.append((ax + adx * t, ay + ady * t))
    for i in range(n):
        ex = novos[(i + 1) % n][0] - novos[i][0]
        ey = novos[(i + 1) % n][1] - novos[i][1]
        if ex * retas[i][2] + ey * retas[i][3] <= 0:      # o lado virou do avesso
            return None
    return novos


def pontos_da_forma(forma, w, h, recuo, params):
    pts = limpar(POR_ID[forma][3](float(w), float(h), params))
    if recuo > 0:
        pts = recuar_poligono(pts, recuo)
    return pts


def cabe_recuo(forma, w, h, recuo, params):
    tipo = POR_ID[forma][2]
    if tipo == 'poli':
        return pontos_da_forma(forma, w, h, recuo, params) is not None
    if tipo == 'elipses':
        return False                                      # sempre pelo encolhimento da seleção
    return 2 * recuo < min(w, h) - 1


def selecionar(image, forma, x, y, w, h, recuo, operacao, params):
    """Seleciona a forma dentro da caixa (x, y, w, h), recuada em `recuo` pixels."""
    tipo = POR_ID[forma][2]
    if tipo in ('poli', 'linha'):
        coords = []
        for px, py in pontos_da_forma(forma, w, h, recuo, params):
            coords.extend([x + px, y + py])
        image.select_polygon(operacao, coords)
    elif tipo == 'elipses':
        for i, (cx, cy, rx, ry) in enumerate(POR_ID[forma][3]):
            image.select_ellipse(operacao if i == 0 else Gimp.ChannelOps.ADD,
                                 x + (cx - rx) * w, y + (cy - ry) * h, 2 * rx * w, 2 * ry * h)
    elif tipo == 'elipse':
        image.select_ellipse(operacao, x + recuo, y + recuo, w - 2 * recuo, h - 2 * recuo)
    elif tipo == 'ret-arred':
        lw, lh = w - 2 * recuo, h - 2 * recuo
        r = max(0.0, min(float(params['raio']) - recuo, lw / 2.0, lh / 2.0))
        image.select_round_rectangle(operacao, x + recuo, y + recuo, lw, lh, r, r)
    else:
        image.select_rectangle(operacao, x + recuo, y + recuo, w - 2 * recuo, h - 2 * recuo)


def selecionar_interior(image, forma, x, y, w, h, borda, params):
    """Seleciona o interior da forma, descontada a borda.
    Devolve False quando a borda é grossa demais e não sobra interior."""
    if cabe_recuo(forma, w, h, borda, params):
        selecionar(image, forma, x, y, w, h, borda, Gimp.ChannelOps.REPLACE, params)
        return True
    if POR_ID[forma][2] not in ('poli', 'elipses'):
        return False
    # Formas curvas ou com pontas finas: encolhe a própria seleção.
    selecionar(image, forma, x, y, w, h, 0, Gimp.ChannelOps.REPLACE, params)
    Gimp.Selection.shrink(image, borda)
    return not Gimp.Selection.is_empty(image)


# ---------------------------------------------------------------------------
# Janela: grade de miniaturas para escolher a forma
# ---------------------------------------------------------------------------

COLUNAS = 9
MINIATURA = 40          # lado da miniatura, em pixels
AZUL = (0.26, 0.56, 0.93)


def desenhar_miniatura(widget, cr, ident):
    """Desenha a forma com o mesmo gerador usado para criá-la na imagem."""
    _id, _nome, tipo, gerador = POR_ID[ident]
    margem = 5.0
    w = widget.get_allocated_width() - 2 * margem
    h = widget.get_allocated_height() - 2 * margem
    estilo = widget.get_style_context()
    tinta = estilo.get_color(estilo.get_state())
    params = {'raio': w * 0.22, 'esp': 2}

    cr.translate(margem, margem)
    cr.set_line_width(1.6)
    cr.set_line_join(1)                                   # cantos arredondados no traço

    def cor_tinta():
        cr.set_source_rgba(tinta.red, tinta.green, tinta.blue, tinta.alpha)

    def caminho_elipse(cx, cy, rx, ry):
        cr.save()
        cr.translate(cx, cy)
        cr.scale(rx, ry)
        cr.new_sub_path()
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()

    if tipo == 'elipses':
        # contorno primeiro, preenchimento por cima: some com as emendas internas
        for cx, cy, rx, ry in gerador:
            caminho_elipse(cx * w, cy * h, rx * w, ry * h)
        cor_tinta()
        cr.set_line_width(3.2)
        cr.stroke()
        for cx, cy, rx, ry in gerador:
            caminho_elipse(cx * w, cy * h, rx * w, ry * h)
            cr.set_source_rgb(*AZUL)
            cr.fill()
        return False

    if tipo in ('poli', 'linha'):
        pts = limpar(gerador(w, h, params))
        cr.move_to(*pts[0])
        for pt in pts[1:]:
            cr.line_to(*pt)
        cr.close_path()
    elif tipo == 'elipse':
        caminho_elipse(w / 2.0, h / 2.0, w / 2.0, h / 2.0)
    elif tipo == 'ret-arred':
        r = params['raio']
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
    else:
        cr.rectangle(0, 0, w, h)

    if tipo == 'linha':
        cor_tinta()
        cr.fill()
    else:
        cr.set_source_rgb(*AZUL)
        cr.fill_preserve()
        cor_tinta()
        cr.stroke()
    return False


def criar_grade(config):
    """Grade de botões com a miniatura de cada forma, ligada à propriedade 'forma'."""
    caixa = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    grade = Gtk.Grid(row_spacing=2, column_spacing=2)
    caixa.pack_start(grade, False, False, 0)
    nome = Gtk.Label(xalign=0.0)
    caixa.pack_start(nome, False, False, 0)

    botoes = {}
    primeiro = None
    for i, (ident, rotulo, _tipo, _gerador) in enumerate(FORMAS):
        botao = Gtk.RadioButton.new_from_widget(primeiro)
        if primeiro is None:
            primeiro = botao
        botao.set_mode(False)                             # aparência de botão, não de bolinha
        botao.set_tooltip_text(rotulo)
        area = Gtk.DrawingArea()
        area.set_size_request(MINIATURA, MINIATURA)
        area.connect('draw', desenhar_miniatura, ident)
        botao.add(area)
        grade.attach(botao, i % COLUNAS, i // COLUNAS, 1, 1)
        botoes[ident] = botao

    def mostrar_nome(ident):
        nome.set_markup('Forma: <b>%s</b>' % GLib.markup_escape_text(POR_ID[ident][1]))

    def ao_alternar(botao, ident):
        if botao.get_active():
            mostrar_nome(ident)
            if config.get_property('forma') != ident:
                config.set_property('forma', ident)

    def ao_mudar_config(*_args):                          # ex.: botão "Redefinir" da janela
        ident = config.get_property('forma')
        if ident in botoes:
            botoes[ident].set_active(True)

    atual = config.get_property('forma')
    if atual not in botoes:
        atual = FORMAS[0][0]
    botoes[atual].set_active(True)
    mostrar_nome(atual)
    for ident, botao in botoes.items():
        botao.connect('toggled', ao_alternar, ident)
    config.connect('notify::forma', ao_mudar_config)
    return caixa


# ---------------------------------------------------------------------------
# Procedimento
# ---------------------------------------------------------------------------

PARASITA = 'criar-forma'      # guarda na camada as opções usadas, para o "Refazer forma"
CAMPOS = ['largura', 'altura', 'preencher', 'cor', 'borda', 'cor-borda', 'raio']


def erro(procedure, mensagem):
    return procedure.new_return_values(
        Gimp.PDBStatusType.CALLING_ERROR,
        GLib.Error.new_literal(Gimp.PlugIn.error_quark(), mensagem, 0))


def cor_para_lista(cor):
    c = cor.get_rgba()
    return [c.red, c.green, c.blue, c.alpha]


def lista_para_cor(valores):
    cor = Gegl.Color.new('black')
    cor.set_rgba(*valores)
    return cor


def ler_opcoes(config):
    cor = config.get_property('cor')
    cor_borda = config.get_property('cor-borda')
    # Chamado por script sem informar as cores, o GIMP entrega uma cor vazia: usa o padrão.
    if cor is None or cor.get_rgba().alpha == 0:
        cor = Gegl.Color.new('#2f7de1')
    if cor_borda is None or cor_borda.get_rgba().alpha == 0:
        cor_borda = Gegl.Color.new('#111111')
    return {
        'forma': config.get_property('forma'),
        'preencher': config.get_property('preencher'),
        'cor': cor,
        'borda': config.get_property('borda'),
        'cor_borda': cor_borda,
        'raio': config.get_property('raio'),
    }


def problema(op, w, h):
    """Devolve a mensagem de erro para opções que não dá para desenhar, ou None."""
    if POR_ID[op['forma']][2] != 'linha' and not op['preencher'] and op['borda'] <= 0:
        return 'Marque o preenchimento ou defina uma borda maior que zero.'
    if w < 2 or h < 2:
        return 'O tamanho é pequeno demais para desenhar a forma.'
    return None


def mostrar_janela(procedure, config):
    """Janela com a grade de miniaturas e os campos padrão do GIMP. True = confirmou."""
    GimpUi.init(procedure.get_name())
    dialog = GimpUi.ProcedureDialog(procedure=procedure, config=config)
    dialog.fill(CAMPOS)
    grade = criar_grade(config)
    area = dialog.get_content_area()
    area.pack_start(grade, False, False, 0)
    area.reorder_child(grade, 0)
    grade.show_all()
    confirmou = dialog.run()
    dialog.destroy()
    return confirmou


def desenhar(image, op, x, y, w, h, camada=None):
    """Desenha a forma na caixa (x, y, w, h). Sem `camada`, cria uma nova;
    com `camada`, redesenha nela e preserva a seleção do usuário."""
    forma, borda = op['forma'], op['borda']
    params = {'raio': op['raio'], 'esp': borda}
    eh_linha = POR_ID[forma][2] == 'linha'
    refazendo = camada is not None

    image.undo_group_start()
    Gimp.context_push()
    try:
        Gimp.context_set_antialias(True)
        Gimp.context_set_feather(False)
        Gimp.context_set_opacity(100.0)
        Gimp.context_set_paint_mode(Gimp.LayerMode.NORMAL)

        selecao_original = Gimp.Selection.save(image) if refazendo else None

        # A camada tem o tamanho da caixa; nas linhas, o tamanho exato do traço
        # (a ponta da seta pode passar da altura da caixa).
        cx, cy, cw, ch = x, y, w, h
        if eh_linha:
            pts = pontos_da_forma(forma, w, h, 0, params)
            x0 = math.floor(min(pt[0] for pt in pts))
            y0 = math.floor(min(pt[1] for pt in pts))
            x1 = math.ceil(max(pt[0] for pt in pts))
            y1 = math.ceil(max(pt[1] for pt in pts))
            cx, cy, cw, ch = x + x0, y + y0, max(1, x1 - x0), max(1, y1 - y0)

        if refazendo:
            if not camada.has_alpha():
                camada.add_alpha()
            camada.resize(cw, ch, 0, 0)
        else:
            tipo = {
                Gimp.ImageBaseType.RGB: Gimp.ImageType.RGBA_IMAGE,
                Gimp.ImageBaseType.GRAY: Gimp.ImageType.GRAYA_IMAGE,
                Gimp.ImageBaseType.INDEXED: Gimp.ImageType.INDEXEDA_IMAGE,
            }[image.get_base_type()]
            camada = Gimp.Layer.new(image, POR_ID[forma][1], cw, ch, tipo, 100.0,
                                    Gimp.LayerMode.NORMAL)
            image.insert_layer(camada, None, 0)
        camada.set_offsets(cx, cy)
        camada.fill(Gimp.FillType.TRANSPARENT)

        def pintar(cor_usada):
            Gimp.context_set_foreground(cor_usada)
            camada.edit_fill(Gimp.FillType.FOREGROUND)

        substituir = Gimp.ChannelOps.REPLACE
        if eh_linha:
            selecionar(image, forma, x, y, w, h, 0, substituir, params)
            pintar(op['cor_borda'])
        elif borda > 0 and op['preencher']:
            # borda por baixo, preenchimento por cima: sem emenda entre os dois
            selecionar(image, forma, x, y, w, h, 0, substituir, params)
            pintar(op['cor_borda'])
            if selecionar_interior(image, forma, x, y, w, h, borda, params):
                pintar(op['cor'])
        elif borda > 0:
            # só o contorno (se a borda cobrir tudo, a forma sai inteira na cor da borda)
            if selecionar_interior(image, forma, x, y, w, h, borda, params):
                interior = Gimp.Selection.save(image)
                selecionar(image, forma, x, y, w, h, 0, substituir, params)
                image.select_item(Gimp.ChannelOps.SUBTRACT, interior)
                image.remove_channel(interior)
            else:
                selecionar(image, forma, x, y, w, h, 0, substituir, params)
            pintar(op['cor_borda'])
        else:
            selecionar(image, forma, x, y, w, h, 0, substituir, params)
            pintar(op['cor'])

        if refazendo:
            image.select_item(substituir, selecao_original)
            image.remove_channel(selecao_original)
        else:
            Gimp.Selection.none(image)

        dados = {
            'forma': forma, 'preencher': op['preencher'], 'borda': borda, 'raio': op['raio'],
            'cor': cor_para_lista(op['cor']), 'cor_borda': cor_para_lista(op['cor_borda']),
            'w': w, 'h': h,                 # caixa da forma
            'bx': x - cx, 'by': y - cy,     # posição da caixa em relação à camada
            'cw': cw, 'ch': ch,             # tamanho da camada ao desenhar
        }
        camada.attach_parasite(Gimp.Parasite.new(PARASITA, 1, json.dumps(dados).encode('utf-8')))
    finally:
        Gimp.context_pop()
        image.undo_group_end()

    Gimp.displays_flush()
    return camada


def criar_forma(procedure, run_mode, image, drawables, config, data):
    # Área da forma: a seleção atual, ou metade da imagem, centralizada.
    iw, ih = image.get_width(), image.get_height()
    _, tem_selecao, x1, y1, x2, y2 = Gimp.Selection.bounds(image)
    if tem_selecao:
        x, y, w, h = x1, y1, x2 - x1, y2 - y1
    else:
        w = h = max(2, min(iw, ih) // 2)
        x, y = (iw - w) // 2, (ih - h) // 2

    if run_mode == Gimp.RunMode.INTERACTIVE:
        # Os campos de tamanho abrem já com o tamanho da seleção, para ajustar à mão.
        config.set_property('largura', w)
        config.set_property('altura', h)
        if not mostrar_janela(procedure, config):
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())

    op = ler_opcoes(config)

    # Tamanho digitado vale mais que o da seleção (0 = usar a seleção).
    # Com seleção, o canto de cima à esquerda fica onde ela começa; sem seleção, centraliza.
    largura = config.get_property('largura')
    altura = config.get_property('altura')
    if largura > 0:
        w = largura
    if altura > 0:
        h = altura
    if not tem_selecao:
        x, y = (iw - w) // 2, (ih - h) // 2

    mensagem = problema(op, w, h)
    if mensagem:
        return erro(procedure, mensagem)

    desenhar(image, op, x, y, w, h)
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


def refazer_forma(procedure, run_mode, image, drawables, config, data):
    camada = drawables[0] if len(drawables) == 1 else None
    parasita = camada.get_parasite(PARASITA) if isinstance(camada, Gimp.Layer) else None
    if parasita is None:
        return erro(procedure, 'Selecione uma única camada criada pelo "Criar forma". '
                               'Formas feitas antes desta versão não guardam as opções: '
                               'é preciso criá-las de novo.')
    try:
        dados = json.loads(bytes(parasita.get_data()).decode('utf-8'))
        op = {
            'forma': dados['forma'], 'preencher': bool(dados['preencher']),
            'borda': int(dados['borda']), 'raio': int(dados['raio']),
            'cor': lista_para_cor(dados['cor']), 'cor_borda': lista_para_cor(dados['cor_borda']),
        }
        if op['forma'] not in POR_ID:
            raise KeyError(op['forma'])
        # Se a camada foi esticada depois de criada, a forma acompanha o tamanho atual.
        fx = camada.get_width() / float(dados['cw'])
        fy = camada.get_height() / float(dados['ch'])
        w = max(2, int(round(dados['w'] * fx)))
        h = max(2, int(round(dados['h'] * fy)))
        _, ox, oy = camada.get_offsets()
        x = ox + int(round(dados['bx'] * fx))
        y = oy + int(round(dados['by'] * fy))
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return erro(procedure, 'Não foi possível ler as opções guardadas nesta camada.')

    nome_antigo = POR_ID[op['forma']][1]

    if run_mode == Gimp.RunMode.INTERACTIVE:
        # A janela abre com as opções da própria forma e o tamanho atual da camada.
        config.set_property('forma', op['forma'])
        config.set_property('preencher', op['preencher'])
        config.set_property('cor', op['cor'])
        config.set_property('borda', op['borda'])
        config.set_property('cor-borda', op['cor_borda'])
        config.set_property('raio', op['raio'])
        config.set_property('largura', w)
        config.set_property('altura', h)
        if not mostrar_janela(procedure, config):
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())
        op = ler_opcoes(config)

    if run_mode != Gimp.RunMode.WITH_LAST_VALS:
        # "Repetir" refaz no tamanho atual da camada; nos outros modos vale o tamanho informado.
        if config.get_property('largura') > 0:
            w = config.get_property('largura')
        if config.get_property('altura') > 0:
            h = config.get_property('altura')

    mensagem = problema(op, w, h)
    if mensagem:
        return erro(procedure, mensagem)

    desenhar(image, op, x, y, w, h, camada)
    if camada.get_name() == nome_antigo:
        camada.set_name(POR_ID[op['forma']][1])
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class CriarForma(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC, PROC_REFAZER]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        Gegl.init(None)

        if name == PROC:
            procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, criar_forma, None)
            procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.ALWAYS)
            procedure.set_menu_label('Criar forma...')
            procedure.set_documentation(
                'Desenha uma forma geométrica numa camada própria',
                'Desenha a forma na área da seleção atual (ou centralizada, se não houver seleção), '
                'com bordas suavizadas, numa camada nova.',
                name)
        else:
            procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, refazer_forma, None)
            procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
            procedure.set_menu_label('Refazer forma...')
            procedure.set_documentation(
                'Redesenha a forma da camada selecionada, sem distorcer',
                'Redesenha uma forma feita pelo "Criar forma" no tamanho atual da camada '
                '(ou em outro tamanho), permitindo também trocar a forma, as cores e a borda.',
                name)
        procedure.set_image_types('*')
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Formas')

        formas = Gimp.Choice.new()
        for i, (ident, rotulo, _tipo, _gerador) in enumerate(FORMAS):
            formas.add(ident, i, rotulo, '')
        procedure.add_choice_argument('forma', 'Forma', 'Forma a desenhar',
                                      formas, 'retangulo', GObject.ParamFlags.READWRITE)

        procedure.add_int_argument('largura', 'Largura (px)',
                                   'Largura da forma em pixels; 0 = largura da seleção ou da camada',
                                   0, 100000, 0, GObject.ParamFlags.READWRITE)
        procedure.add_int_argument('altura', 'Altura (px)',
                                   'Altura da forma em pixels; 0 = altura da seleção ou da camada',
                                   0, 100000, 0, GObject.ParamFlags.READWRITE)

        procedure.add_boolean_argument('preencher', 'Preencher', 'Preenche o interior da forma',
                                       True, GObject.ParamFlags.READWRITE)
        cor = Gegl.Color.new('#2f7de1')
        procedure.add_color_argument('cor', 'Cor do preenchimento', 'Cor do preenchimento',
                                     False, cor, GObject.ParamFlags.READWRITE)

        procedure.add_int_argument('borda', 'Espessura da borda / linha (px)',
                                   'Espessura da borda (ou da linha) em pixels; 0 = sem borda',
                                   0, 500, 4, GObject.ParamFlags.READWRITE)
        cor_borda = Gegl.Color.new('#111111')
        procedure.add_color_argument('cor-borda', 'Cor da borda / linha', 'Cor da borda ou da linha',
                                     False, cor_borda, GObject.ParamFlags.READWRITE)

        procedure.add_int_argument('raio', 'Raio dos cantos (px)',
                                   'Usado no retângulo arredondado e no balão de fala',
                                   0, 2000, 20, GObject.ParamFlags.READWRITE)
        return procedure


Gimp.main(CriarForma.__gtype__, sys.argv)
