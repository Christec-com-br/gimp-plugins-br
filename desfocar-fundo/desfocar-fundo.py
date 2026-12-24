#!/usr/bin/env python3
# Desfocar fundo — plugin para GIMP 3.
#
# Camada > Desfocar fundo...
# Efeito "modo retrato": o assunto continua nítido e o fundo fica desfocado.
# O assunto é separado com o plugin "Remover fundo" (máscara de camada) e uma cópia
# desfocada da foto entra numa camada própria, embaixo. Rodar de novo na mesma camada
# substitui o desfoque anterior.
#
# Licença: GPL v3 ou posterior.

import sys

import gi
gi.require_version('Gimp', '3.0')
gi.require_version('GimpUi', '3.0')
from gi.repository import Gimp
from gi.repository import GimpUi
from gi.repository import GLib
from gi.repository import GObject

PROC = 'python-fu-desfocar-fundo'
PROC_ATUALIZAR = 'python-fu-atualizar-desfoque'
INTENSIDADE_PADRAO = 12
PROC_REMOVER = 'python-fu-remover-fundo'
MARCA = 'desfocar-fundo'        # parasita da camada criada: "origem|intensidade"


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


def anteriores(image, camada):
    """Fundos desfocados feitos antes para esta camada: lista de (camada do fundo, intensidade)."""
    origem = str(camada.get_tattoo())
    achados = []
    for item in todas_as_camadas(image.get_layers()):
        parasita = item.get_parasite(MARCA)
        if parasita is None:
            continue
        partes = bytes(parasita.get_data()).decode('utf-8', 'replace').split('|')
        if partes[0] != origem:
            continue
        try:
            intensidade = int(partes[1])
        except (IndexError, ValueError):
            intensidade = INTENSIDADE_PADRAO
        achados.append((item, intensidade))
    return achados


def camada_escolhida(drawables):
    """Devolve (camada, estava_na_mascara). Aceita a camada ou a máscara dela selecionada."""
    item = drawables[0] if len(drawables) == 1 else None
    if isinstance(item, Gimp.LayerMask):
        return Gimp.Layer.from_mask(item), True
    if isinstance(item, Gimp.Layer) and not item.is_group():
        return item, False
    return None, False


def remover_fundo(image, camada):
    """Chama o plugin Remover fundo. Devolve a mensagem de erro, ou None."""
    proc = Gimp.get_pdb().lookup_procedure(PROC_REMOVER)
    if proc is None:
        return 'Este comando precisa do plugin "Remover fundo", que não está instalado.'
    cfg = proc.create_config()
    cfg.set_property('run-mode', Gimp.RunMode.NONINTERACTIVE)
    cfg.set_property('image', image)
    cfg.set_core_object_array('drawables', [camada])
    if proc.run(cfg).index(0) != Gimp.PDBStatusType.SUCCESS:
        return 'Não foi possível separar o assunto do fundo.'
    return None


def desfocar(camada, intensidade):
    filtro = Gimp.DrawableFilter.new(camada, 'gegl:gaussian-blur', 'Desfoque')
    cfg = filtro.get_config()
    cfg.set_property('std-dev-x', float(intensidade))
    cfg.set_property('std-dev-y', float(intensidade))
    filtro.update()
    camada.merge_filter(filtro)


def desfocar_fundo(procedure, run_mode, image, drawables, config, data):
    camada, na_mascara = camada_escolhida(drawables)
    if camada is None:
        return erro(procedure, 'Selecione uma única camada (que não seja um grupo).')

    if run_mode == Gimp.RunMode.INTERACTIVE:
        GimpUi.init(procedure.get_name())
        dialog = GimpUi.ProcedureDialog(procedure=procedure, config=config)
        dialog.fill(['intensidade'])
        confirmou = dialog.run()
        dialog.destroy()
        if not confirmou:
            return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())

    return aplicar(procedure, image, camada, na_mascara, config.get_property('intensidade'))


def atualizar_desfoque(procedure, run_mode, image, drawables, config, data):
    camada, na_mascara = camada_escolhida(drawables)
    if camada is None:
        return erro(procedure, 'Selecione uma única camada (que não seja um grupo).')
    feitos = anteriores(image, camada)
    if not feitos or camada.get_mask() is None:
        return erro(procedure, 'Esta camada ainda não tem fundo desfocado. '
                               'Use primeiro Camada > Desfocar fundo...')
    return aplicar(procedure, image, camada, na_mascara, feitos[0][1])


def aplicar(procedure, image, camada, na_mascara, intensidade):
    Gimp.progress_init('Processando… desfocando o fundo')
    image.undo_group_start()
    try:
        # O assunto fica separado por máscara; a foto inteira continua guardada na camada.
        if camada.get_mask() is None:
            falha = remover_fundo(image, camada)
            if falha:
                return erro(procedure, falha)
            Gimp.progress_init('Processando… desfocando o fundo')

        selecao_original = Gimp.Selection.save(image)
        Gimp.Selection.none(image)
        for antigo, _ in anteriores(image, camada):
            image.remove_layer(antigo)

        # Duas cópias da foto: a de baixo é desfocada inteira; na de cima o assunto é
        # apagado antes do desfoque, para as cores dele não vazarem para o fundo (halo).
        copias = []
        for _ in range(2):
            copia = Gimp.Layer.new_from_drawable(camada, image)
            image.insert_layer(copia, camada.get_parent(), image.get_item_position(camada) + 1)
            if copia.get_mask() is not None:
                copia.remove_mask(Gimp.MaskApplyMode.DISCARD)
            copia.set_visible(True)
            copia.set_opacity(100.0)
            copias.append(copia)
        base, limpa = copias                # "limpa" entrou por último: fica acima de "base"
        if not limpa.has_alpha():
            limpa.add_alpha()
        image.select_item(Gimp.ChannelOps.REPLACE, camada.get_mask())
        Gimp.Selection.grow(image, 3)
        limpa.edit_clear()
        Gimp.Selection.none(image)
        desfocar(base, intensidade)
        desfocar(limpa, intensidade)
        # O desfoque deixa a borda do buraco semitransparente: volta a ser opaca, sem mudar a cor.
        limpa.levels(Gimp.HistogramChannel.ALPHA, 0.0, 0.03, True, 1.0, 0.0, 1.0, True)
        fundo = image.merge_down(limpa, Gimp.MergeType.EXPAND_AS_NECESSARY)
        fundo.set_name('Fundo desfocado')
        fundo.attach_parasite(Gimp.Parasite.new(MARCA, 1, ('%d|%d' % (camada.get_tattoo(), intensidade)).encode('utf-8')))

        image.select_item(Gimp.ChannelOps.REPLACE, selecao_original)
        image.remove_channel(selecao_original)
        image.set_selected_layers([camada])
        if na_mascara:
            camada.set_edit_mask(True)      # continua pronto para pintar a máscara
    finally:
        image.undo_group_end()
        Gimp.progress_end()

    Gimp.displays_flush()
    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


class DesfocarFundo(Gimp.PlugIn):
    def do_query_procedures(self):
        return [PROC, PROC_ATUALIZAR]

    def do_set_i18n(self, procname):
        return False

    def do_create_procedure(self, name):
        if name == PROC_ATUALIZAR:
            procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN,
                                                atualizar_desfoque, None)
            procedure.set_image_types('RGB*, GRAY*')
            procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
            procedure.set_menu_label('Atualizar desfoque')
            procedure.set_documentation(
                'Refaz o fundo desfocado depois de corrigir a máscara',
                'Depois de corrigir a máscara da camada com o pincel, refaz o fundo desfocado '
                'a partir da máscara corrigida, com a mesma intensidade de antes.',
                name)
            procedure.set_attribution('Filipe', 'Filipe', '2026')
            procedure.add_menu_path('<Image>/Layer')
            return procedure
        procedure = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, desfocar_fundo, None)
        procedure.set_image_types('RGB*, GRAY*')
        procedure.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
        procedure.set_menu_label('Desfocar fundo...')
        procedure.set_documentation(
            'Deixa o fundo desfocado e o assunto nítido (modo retrato)',
            'Separa o assunto com o plugin "Remover fundo" e coloca embaixo uma cópia desfocada '
            'da foto, numa camada própria. Rodar de novo substitui o desfoque anterior.',
            name)
        procedure.set_attribution('Filipe', 'Filipe', '2026')
        procedure.add_menu_path('<Image>/Layer')
        procedure.add_int_argument('intensidade', 'Intensidade do desfoque (px)',
                                   'Quanto maior, mais desfocado fica o fundo',
                                   1, 500, INTENSIDADE_PADRAO, GObject.ParamFlags.READWRITE)
        return procedure


Gimp.main(DesfocarFundo.__gtype__, sys.argv)
