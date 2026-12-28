# Motor do plugin "Apagar objeto" do GIMP.
# Roda fora do GIMP, no ambiente Python do Remover fundo (onnxruntime, numpy, scipy, pillow):
#     python motor.py entrada.png mascara.png saida.png modelo.onnx
# mascara.png: branco onde é para apagar. Grava saida.png, do mesmo tamanho da entrada, e
# escreve na saída padrão o retângulo que mudou: "x0 y0 x1 y1".
# O modelo é o LaMa convertido por ferramentas/converter.py, que aceita qualquer altura e
# largura.

import sys

LADO_MINIMO = 512       # a janela em volta do objeto nunca é menor do que isto
LADO_MAXIMO = 1280      # maior lado que o modelo recebe; janela maior é reduzida antes
ESPESSURA_MAXIMA = 224  # área mais larga do que isto é reduzida antes de ir para o modelo:
                        # com um vazio grande demais ele perde a estrutura do fundo e o
                        # preenchimento sai lavado e acinzentado
CONTEXTO = 2.0          # a janela tem este tanto do tamanho do objeto, para a IA ver o entorno
EMENDA = 3              # largura, em pixels, da transição entre o trecho refeito e o original
MULTIPLO = 8            # o modelo reduz a imagem 8 vezes por dentro
FOLGA_MAXIMA = 64       # igual à FOLGA do plugin


class Aviso(Exception):
    """Problema que a pessoa resolve sozinha: o plugin mostra a mensagem como está."""


def folga(area):
    """Quantos pixels crescer a área marcada, para levar junto a borda do objeto."""
    return int(round(max(4.0, min(float(FOLGA_MAXIMA), 0.04 * area ** 0.5))))


def janela(inicio, fim, lado, limite):
    """Trecho de tamanho `lado` centrado em [inicio, fim), empurrado para dentro de [0, limite)."""
    lado = min(lado, limite)
    a = (inicio + fim) // 2 - lado // 2
    a = max(0, min(a, limite - lado))
    return a, a + lado


def espessura(furo):
    """Diâmetro do maior círculo que cabe dentro da área a refazer."""
    from scipy import ndimage

    passo = max(1, max(furo.shape) // 1024)             # em janela grande, mede por amostragem
    return 2.0 * passo * float(ndimage.distance_transform_edt(furo[::passo, ::passo]).max())


def preencher(sessao, pedaco, furo):
    """Refaz com a IA a parte `furo` de `pedaco` (H W 3, de 0 a 1). Devolve o pedaço inteiro."""
    import numpy as np
    from PIL import Image

    def redimensionar(matriz, largura, altura, filtro):
        canais = [Image.fromarray(matriz[..., c]).resize((largura, altura), filtro)
                  for c in range(matriz.shape[2])]
        return np.stack([np.asarray(c) for c in canais], axis=2)

    h, w = furo.shape
    # Reduz o bastante para o vazio caber no que o modelo dá conta, mas sem deixar o lado
    # menor da janela abaixo de LADO_MINIMO, e nunca amplia.
    escala = max(ESPESSURA_MAXIMA / max(espessura(furo), 1.0), LADO_MINIMO / float(min(h, w)))
    escala = min(1.0, escala, LADO_MAXIMO / float(max(h, w)))
    th = max(1, int(round(h * escala)))
    tw = max(1, int(round(w * escala)))
    if (th, tw) != (h, w):
        cor = redimensionar(pedaco, tw, th, Image.LANCZOS)
        mascara = np.asarray(Image.fromarray(furo.astype(np.float32))
                             .resize((tw, th), Image.BILINEAR)) > 0.01
    else:
        cor, mascara = pedaco, furo

    # O modelo quer lados múltiplos de 8 e não muito pequenos: completa espelhando a borda.
    # O furo é espelhado junto, senão o reflexo do objeto entraria como fundo conhecido.
    sobra_h = max(64, th + (-th) % MULTIPLO) - th
    sobra_w = max(64, tw + (-tw) % MULTIPLO) - tw
    if sobra_h or sobra_w:
        cor = np.pad(cor, ((0, sobra_h), (0, sobra_w), (0, 0)), mode='symmetric')
        mascara = np.pad(mascara, ((0, sobra_h), (0, sobra_w)), mode='symmetric')
    cor = np.clip(cor, 0.0, 1.0).astype(np.float32)

    refeito = sessao.run(None, {
        'image': np.ascontiguousarray(cor.transpose(2, 0, 1)[None]),
        'mask': np.ascontiguousarray(mascara.astype(np.float32)[None, None]),
    })[0][0].transpose(1, 2, 0)
    refeito = np.clip(refeito[:th, :tw], 0.0, 1.0).astype(np.float32)

    if (th, tw) != (h, w):
        refeito = redimensionar(refeito, w, h, Image.BICUBIC)
    return np.clip(refeito, 0.0, 1.0)


def main():
    entrada, arquivo_mascara, saida, modelo = sys.argv[1:5]

    import numpy as np
    import onnxruntime as ort
    from PIL import Image
    from scipy import ndimage

    Image.MAX_IMAGE_PIXELS = None               # o arquivo vem do próprio GIMP
    original = Image.open(entrada)
    alfa = original.getchannel('A') if 'A' in original.getbands() else None
    cor = np.asarray(original.convert('RGB'), dtype=np.float32) / 255.0
    marcado = np.asarray(Image.open(arquivo_mascara).convert('L')) > 127
    altura, largura = marcado.shape
    if cor.shape[:2] != marcado.shape:
        raise ValueError('a máscara não tem o tamanho da camada')
    if not marcado.any():
        raise ValueError('nada foi marcado para apagar')

    apagar = ndimage.distance_transform_edt(~marcado) <= folga(marcado.sum())
    if apagar.all():
        raise Aviso('A seleção cobre a camada inteira: não sobra fundo para a IA se basear. '
                    'Selecione só o objeto que quer apagar.')

    opcoes = ort.SessionOptions()
    opcoes.log_severity_level = 3
    sessao = ort.InferenceSession(modelo, sess_options=opcoes, providers=['CPUExecutionProvider'])

    falta = apagar.copy()
    while falta.any():
        rotulos, _ = ndimage.label(falta)
        fatias = ndimage.find_objects(rotulos)
        fy, fx = fatias[0]
        maior = max(fy.stop - fy.start, fx.stop - fx.start)
        lado = int(max(LADO_MINIMO, CONTEXTO * maior))
        y0, y1 = janela(fy.start, fy.stop, lado, altura)
        x0, x1 = janela(fx.start, fx.stop, lado, largura)

        # Aproveita a mesma passada para os outros objetos que cabem inteiros na janela.
        inteiros = [i + 1 for i, (sy, sx) in enumerate(fatias)
                    if sy.start >= y0 and sy.stop <= y1 and sx.start >= x0 and sx.stop <= x1]
        colar = np.isin(rotulos[y0:y1, x0:x1], inteiros)

        pedaco = cor[y0:y1, x0:x1]
        refeito = preencher(sessao, pedaco, falta[y0:y1, x0:x1])

        peso = ndimage.distance_transform_edt(~colar)
        peso = np.clip(1.0 - peso / EMENDA, 0.0, 1.0).astype(np.float32)[..., None]
        cor[y0:y1, x0:x1] = pedaco * (1.0 - peso) + refeito * peso
        falta[y0:y1, x0:x1] &= ~colar

    final = Image.fromarray((cor * 255.0 + 0.5).astype(np.uint8), 'RGB')
    if alfa is not None:
        final.putalpha(alfa)
    final.save(saida, compress_level=1)         # arquivo de passagem: o que importa é ser rápido

    linhas = np.flatnonzero(apagar.any(axis=1))
    colunas = np.flatnonzero(apagar.any(axis=0))
    sys.stdout.write('%d %d %d %d\n' % (max(colunas[0] - EMENDA, 0), max(linhas[0] - EMENDA, 0),
                                        min(colunas[-1] + 1 + EMENDA, largura),
                                        min(linhas[-1] + 1 + EMENDA, altura)))


if __name__ == '__main__':
    try:
        main()
    except Aviso as exc:
        sys.stderr.write('AVISO: %s\n' % exc)
        sys.exit(1)
    except Exception as exc:                      # a mensagem volta para o GIMP pelo stderr
        sys.stderr.write('%s: %s\n' % (type(exc).__name__, exc))
        sys.exit(1)
