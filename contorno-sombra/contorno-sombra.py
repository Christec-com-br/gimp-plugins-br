#!/usr/bin/env python3
# Contorno e sombra — plugin para GIMP 3.
#
# Camada > Contorno e sombra...
# Cria, embaixo da camada selecionada, um contorno (estilo adesivo) e/ou uma sombra
# suave que acompanham o formato do que está visível na camada (transparência e máscara).
# Cada efeito fica numa camada própria; rodar de novo na mesma camada substitui os anteriores.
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

PROC = 'python-fu-contorno-sombra'
MARCA = 'contorno-sombra'       # parasita das camadas criadas: guarda a camada de origem
CAMPOS = ['contorno', 'espessura', 'cor-contorno',
          'sombra', 'sombra-x', 'sombra-y', 'desfoque', 'cor-sombra', 'opacidade']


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
    """Tira o contorno e a sombra feitos antes para esta mesma camada."""
    origem = str(camada.get_tattoo())
    for item in list(todas_as_camadas(image.get_layers())):
        parasita = item.get_parasite(MARCA)
        if parasita is not None and bytes(parasita.get_data()).decode('utf-8', 'replace') == origem:
            image.remove_layer(item)


def selecionar_formato(image, camada):
    """Seleção com o formato do que está visível na camada."""
    image.select_item(Gimp.ChannelOps.REPLACE, camada)
    mascara = camada.get_mask()
    if mascara is not None:
        image.select_item(Gimp.ChannelOps.INTERSECT, mascara)


def nova_camada(image, camada, nome, cor, opacidade=100.0):
    """Camada do tamanho da imagem, logo abaixo da camada de origem, pintada na seleção."""
    tipo = (Gimp.ImageType.GRAYA_IMAGE if image.get_base_type() == Gimp.ImageBaseType.GRAY
            else Gimp.ImageType.RGBA_IMAGE)
    nova = Gimp.Layer.new(image, nome, image.get_width(), image.get_height(), tipo,
                          opacidade, Gimp.LayerMode.NORMAL)
    image.insert_layer(nova, camada.get_parent(), image.get_item_position(camada) + 1)
    nova.fill(Gimp.FillType.TRANSPARENT)
    Gimp.context_set_foreground(cor)
    nova.edit_fill(Gimp.FillType.FOREGROUND)
    nova.attach_parasite(Gimp.Parasite.new(MARCA, 1, str(camada.get_tattoo()).encode('utf-8')))
    return nova


def ler_opcoes(config):
    cor_contorno = config.get_property('cor-contorno')
    cor_sombra = config.get_property('cor-sombra')
    # Chamado por script sem informar as cores, o GIMP entrega uma cor vazia: usa o padrão.
    if cor_contorno is None or cor_contorno.get_rgba().alpha == 0:
        cor_contorno = Gegl.Color.new('#ffffff')
    if cor_sombra is None or cor_sombra.get_rgba().alpha == 0:
        cor_sombra = Gegl.Color.new('#000000')
    return {
        'contorno': config.get_property('contorno'),
        'espessura': config.get_property('espessura'),
        'cor_contorno': cor_contorno,
        'sombra': config.get_property('sombra'),
        'sombra_x': config.get_property('sombra-x'),
        'sombra_y': config.get_property('sombra-y'),
        'desfoque': config.get_property('desfoque'),
        'cor_sombra': cor_sombra,
        'opacidade': config.get_property('opacidade'),
    }


def contorno_sombra(procedure, run_mode, image, drawables, config, data):
    camada = drawables[0] if len(drawables) == 1 else None
    if not isinstance(camada, Gimp.Layer):
        return erro(procedure, 'Selecione uma única camada.')

    if run_mode == Gimp.RunMode.INTERACTIVE:
        GimpUi.init(procedure.get_name())
        dialog = GimpUi.ProcedureDialog(procedure=procedure, config=config)
        dialog.fill(CAMPOS)
        confirmou = dialog.run()
        dialog.destroy()
        if not confirmou:
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())

    op = ler_opcoes(config)
    com_contorno = op['contorno'] and op['espessura'] > 0
    if not com_contorno and not op['sombra']:
        return erro(procedure, 'Marque o contorno, a sombra ou os dois.')

    Gimp.progress_init('Processando… contorno e sombra')
    image.undo_group_start()
    Gimp.context_push()
    try:
        Gimp.context_set_opacity(100.0)
        Gimp.context_set_paint_mode(Gimp.LayerMode.NORMAL)
        selecao_original = Gimp.Selection.save(image)
        remover_anteriores(image, camada)

        selecionar_formato(image, camada)
        if Gimp.Selection.is_empty(image):
            image.select_item(Gimp.ChannelOps.REPLACE, selecao_original)
            image.remove_channel(selecao_original)
            return erro(procedure, 'A camada está vazia: não há formato para contornar.')

        if com_contorno:
            Gimp.Selection.grow(image, op['espessura'])
        formato = Gimp.Selection.save(image)    # formato + contorno: é o que projeta a sombra

        # A sombra entra primeiro, para ficar embaixo do contorno.
        if op['sombra']:
            if op['desfoque'] > 0:
                Gimp.Selection.feather(image, op['desfoque'])
            sombra = nova_camada(image, camada, 'Sombra', op['cor_sombra'], op['opacidade'])
            sombra.set_offsets(op['sombra_x'], op['sombra_y'])
        if com_contorno:
            image.select_item(Gimp.ChannelOps.REPLACE, formato)
            nova_camada(image, camada, 'Contorno', op['cor_contorno'])

        image.remove_channel(formato)
        image.select_item(Gimp.ChannelOps.REPLACE, selecao_original)
        image.remove_channel(selecao_original)
        image.set_selected_layers([camada])
    finally:
        Gimp.context_pop()
        image.undo_group_end()
        Gimp.progress_end()

    Gimp.displays_flush()
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class ContornoSombra(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        Gegl.init(None)
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, contorno_sombra, None)
        procedure.set_image_types('RGB*, GRAY*')
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
        procedure.set_menu_label('Contorno e sombra...')
        procedure.set_documentation(
            'Cria um contorno e/ou uma sombra em volta do que está na camada',
            'Cria, embaixo da camada selecionada, um contorno (estilo adesivo) e/ou uma sombra '
            'suave, cada um numa camada própria. Rodar de novo substitui os anteriores.',
            name)
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Layer')

        procedure.add_boolean_argument('contorno', 'Contorno', 'Cria o contorno em volta do formato',
                                       True, GObject.ParamFlags.READWRITE)
        procedure.add_int_argument('espessura', 'Espessura do contorno (px)',
                                   'Espessura do contorno em pixels',
                                   0, 500, 12, GObject.ParamFlags.READWRITE)
        procedure.add_color_argument('cor-contorno', 'Cor do contorno', 'Cor do contorno',
                                     False, Gegl.Color.new('#ffffff'), GObject.ParamFlags.READWRITE)

        procedure.add_boolean_argument('sombra', 'Sombra', 'Cria a sombra',
                                       True, GObject.ParamFlags.READWRITE)
        procedure.add_int_argument('sombra-x', 'Sombra: deslocamento horizontal (px)',
                                   'Positivo = para a direita; negativo = para a esquerda',
                                   -1000, 1000, 8, GObject.ParamFlags.READWRITE)
        procedure.add_int_argument('sombra-y', 'Sombra: deslocamento vertical (px)',
                                   'Positivo = para baixo; negativo = para cima',
                                   -1000, 1000, 8, GObject.ParamFlags.READWRITE)
        procedure.add_int_argument('desfoque', 'Sombra: suavidade (px)',
                                   'Quanto a sombra é desfocada; 0 = sombra dura',
                                   0, 500, 20, GObject.ParamFlags.READWRITE)
        procedure.add_color_argument('cor-sombra', 'Cor da sombra', 'Cor da sombra',
                                     False, Gegl.Color.new('#000000'), GObject.ParamFlags.READWRITE)
        procedure.add_int_argument('opacidade', 'Sombra: opacidade (%)',
                                   'Opacidade da camada da sombra',
                                   0, 100, 50, GObject.ParamFlags.READWRITE)
        return procedure


Gimp.main(ContornoSombra.__gtype__, sys.argv)
