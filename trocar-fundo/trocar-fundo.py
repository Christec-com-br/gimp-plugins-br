#!/usr/bin/env python3
# Trocar fundo — plugin para GIMP 3.
#
# Camada > Trocar fundo...
# Coloca um fundo novo (cor, degradê ou imagem) atrás da camada selecionada.
# Se a camada ainda tem o fundo original, ele é removido antes com o plugin
# "Remover fundo". O fundo novo fica numa camada própria, do tamanho da imagem;
# rodar de novo na mesma camada substitui o fundo anterior.
#
# Licença: GPL v3 ou posterior.

import sys

import gi
gi.require_version('Gimp', '3.0')
gi.require_version('GimpUi', '3.0')
gi.require_version('Gegl', '0.4')
from gi.repository import Gimp
from gi.repository import GimpUi
from gi.repository import Gegl
from gi.repository import GLib
from gi.repository import GObject

PROC = 'python-fu-trocar-fundo'
PROC_REMOVER = 'python-fu-remover-fundo'
MARCA = 'trocar-fundo'          # parasita da camada criada: guarda a camada de origem
CAMPOS = ['tipo', 'cor', 'cor-final', 'direcao', 'imagem']


def erro(procedure, mensagem):
    return procedure.new_return_values(
        Gimp.PDBStatusType.EXECUTION_ERROR,
        GLib.Error.new_literal(Gimp.PlugIn.error_quark(), mensagem, 0))


def todas_as_camadas(itens):
    for item in itens:
        yield item
        if item.is_group():
            for filho in todas_as_camadas(item.get_children()):
                yield filho


def remover_anteriores(image, camada):
    """Tira o fundo novo feito antes para esta mesma camada."""
    origem = str(camada.get_tattoo())
    for item in list(todas_as_camadas(image.get_layers())):
        parasita = item.get_parasite(MARCA)
        if parasita is not None and bytes(parasita.get_data()).decode('utf-8', 'replace') == origem:
            image.remove_layer(item)


def ainda_tem_fundo(camada):
    """True se a camada é toda opaca, ou seja, o fundo original ainda está nela."""
    if camada.get_mask() is not None:
        return False
    if not camada.has_alpha():
        return True
    try:
        resultado = camada.histogram(Gimp.HistogramChannel.ALPHA, 0.0, 0.98)
        return resultado[5] == 0            # nenhum pixel transparente ou semitransparente
    except Exception:
        return False


def remover_fundo(image, camada):
    """Chama o plugin Remover fundo. Devolve a mensagem de erro, ou None."""
    proc = Gimp.get_pdb().lookup_procedure(PROC_REMOVER)
    if proc is None:
        return ('Esta camada ainda tem o fundo original e o plugin "Remover fundo" não está '
                'instalado. Instale-o ou remova o fundo antes.')
    cfg = proc.create_config()
    cfg.set_property('run-mode', Gimp.RunMode.NONINTERACTIVE)
    cfg.set_property('image', image)
    cfg.set_core_object_array('drawables', [camada])
    resultado = proc.run(cfg)
    if resultado.index(0) != Gimp.PDBStatusType.SUCCESS:
        return 'Não foi possível remover o fundo original da camada.'
    return None


def tipo_de_camada(image):
    return (Gimp.ImageType.GRAYA_IMAGE if image.get_base_type() == Gimp.ImageBaseType.GRAY
            else Gimp.ImageType.RGBA_IMAGE)


def pintar_cor(fundo, cor):
    Gimp.context_set_foreground(cor)
    fundo.fill(Gimp.FillType.FOREGROUND)


def pintar_degrade(fundo, cor, cor_final, direcao):
    w, h = fundo.get_width(), fundo.get_height()
    Gimp.context_set_foreground(cor)
    Gimp.context_set_background(cor_final)
    Gimp.context_set_gradient_fg_bg_rgb()
    Gimp.context_set_gradient_reverse(False)
    Gimp.context_set_gradient_repeat_mode(Gimp.RepeatMode.NONE)
    x2, y2 = {'vertical': (0, h), 'horizontal': (w, 0)}.get(direcao, (w, h))
    fundo.fill(Gimp.FillType.TRANSPARENT)
    fundo.edit_gradient_fill(Gimp.GradientType.LINEAR, 0, False, 1, 0.0, True, 0, 0, x2, y2)


def camada_de_imagem(image, arquivo):
    """Carrega o arquivo como camada que cobre a imagem inteira, centralizada, sem distorcer."""
    fundo = Gimp.file_load_layer(Gimp.RunMode.NONINTERACTIVE, image, arquivo)
    fundo.set_name('Fundo novo')
    return fundo


def ajustar_para_cobrir(image, fundo):
    w, h = image.get_width(), image.get_height()
    fw, fh = fundo.get_width(), fundo.get_height()
    escala = max(w / fw, h / fh)
    nw, nh = max(w, int(round(fw * escala))), max(h, int(round(fh * escala)))
    fundo.scale(nw, nh, False)
    fundo.set_offsets((w - nw) // 2, (h - nh) // 2)
    fundo.resize_to_image_size()            # corta a sobra


def trocar_fundo(procedure, run_mode, image, drawables, config, data):
    camada = drawables[0] if len(drawables) == 1 else None
    if not isinstance(camada, Gimp.Layer) or camada.is_group():
        return erro(procedure, 'Selecione uma única camada (que não seja um grupo).')

    if run_mode == Gimp.RunMode.INTERACTIVE:
        GimpUi.init(procedure.get_name())
        dialog = GimpUi.ProcedureDialog(procedure=procedure, config=config)
        dialog.fill(CAMPOS)
        confirmou = dialog.run()
        dialog.destroy()
        if not confirmou:
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())

    tipo = config.get_property('tipo')
    direcao = config.get_property('direcao')
    cor = config.get_property('cor')
    cor_final = config.get_property('cor-final')
    arquivo = config.get_property('imagem')
    # Chamado por script sem informar as cores, o GIMP entrega uma cor vazia: usa o padrão.
    if cor is None or cor.get_rgba().alpha == 0:
        cor = Gegl.Color.new('#ffffff')
    if cor_final is None or cor_final.get_rgba().alpha == 0:
        cor_final = Gegl.Color.new('#2f7de1')
    if tipo == 'imagem':
        if arquivo is None or not arquivo.query_exists(None):
            return erro(procedure, 'Escolha o arquivo da imagem que vai ser o fundo.')

    Gimp.progress_init('Processando… trocando o fundo')
    image.undo_group_start()
    Gimp.context_push()
    try:
        if ainda_tem_fundo(camada):
            falha = remover_fundo(image, camada)
            if falha:
                return erro(procedure, falha)
            Gimp.progress_init('Processando… trocando o fundo')

        Gimp.context_set_opacity(100.0)
        Gimp.context_set_paint_mode(Gimp.LayerMode.NORMAL)
        selecao_original = Gimp.Selection.save(image)
        Gimp.Selection.none(image)
        remover_anteriores(image, camada)

        if tipo == 'imagem':
            try:
                fundo = camada_de_imagem(image, arquivo)
            except GLib.Error as falha:
                image.select_item(Gimp.ChannelOps.REPLACE, selecao_original)
                image.remove_channel(selecao_original)
                return erro(procedure, 'Não foi possível abrir a imagem do fundo: ' + falha.message)
        else:
            fundo = Gimp.Layer.new(image, 'Fundo novo', image.get_width(), image.get_height(),
                                   tipo_de_camada(image), 100.0, Gimp.LayerMode.NORMAL)
        image.insert_layer(fundo, camada.get_parent(), image.get_item_position(camada) + 1)

        if tipo == 'imagem':
            ajustar_para_cobrir(image, fundo)
        elif tipo == 'degrade':
            pintar_degrade(fundo, cor, cor_final, direcao)
        else:
            pintar_cor(fundo, cor)
        fundo.attach_parasite(Gimp.Parasite.new(MARCA, 1, str(camada.get_tattoo()).encode('utf-8')))

        image.select_item(Gimp.ChannelOps.REPLACE, selecao_original)
        image.remove_channel(selecao_original)
        image.set_selected_layers([camada])
    finally:
        Gimp.context_pop()
        image.undo_group_end()
        Gimp.progress_end()

    Gimp.displays_flush()
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class TrocarFundo(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        Gegl.init(None)
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, trocar_fundo, None)
        procedure.set_image_types('RGB*, GRAY*')
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
        procedure.set_menu_label('Trocar fundo...')
        procedure.set_documentation(
            'Coloca um fundo novo (cor, degradê ou imagem) atrás da camada',
            'Coloca um fundo novo atrás da camada selecionada, numa camada própria. Se a camada '
            'ainda tem o fundo original, ele é removido antes com o plugin "Remover fundo".',
            name)
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Layer')

        tipos = Gimp.Choice.new()
        tipos.add('cor', 0, 'Cor única', '')
        tipos.add('degrade', 1, 'Degradê', '')
        tipos.add('imagem', 2, 'Imagem', '')
        procedure.add_choice_argument('tipo', 'Fundo novo', 'Tipo do fundo novo',
                                      tipos, 'cor', GObject.ParamFlags.READWRITE)
        procedure.add_color_argument('cor', 'Cor (ou cor inicial do degradê)',
                                     'Cor do fundo, ou a primeira cor do degradê',
                                     False, Gegl.Color.new('#ffffff'), GObject.ParamFlags.READWRITE)
        procedure.add_color_argument('cor-final', 'Degradê: cor final', 'Segunda cor do degradê',
                                     False, Gegl.Color.new('#2f7de1'), GObject.ParamFlags.READWRITE)
        direcoes = Gimp.Choice.new()
        direcoes.add('vertical', 0, 'De cima para baixo', '')
        direcoes.add('horizontal', 1, 'Da esquerda para a direita', '')
        direcoes.add('diagonal', 2, 'Na diagonal', '')
        procedure.add_choice_argument('direcao', 'Degradê: direção', 'Direção do degradê',
                                      direcoes, 'vertical', GObject.ParamFlags.READWRITE)
        procedure.add_file_argument('imagem', 'Imagem do fundo',
                                    'Arquivo usado quando o fundo novo é uma imagem',
                                    Gimp.FileChooserAction.OPEN, True, None,
                                    GObject.ParamFlags.READWRITE)
        return procedure


Gimp.main(TrocarFundo.__gtype__, sys.argv)
