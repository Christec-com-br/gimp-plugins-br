# Motor do plugin "Apagar objeto" do GIMP.
# Roda fora do GIMP, no ambiente Python do Remover fundo (onnxruntime, numpy, scipy, pillow):
#     python motor.py entrada.png mascara.png saida.png modelo.onnx
# mascara.png: branco onde é para apagar. Grava saida.png, do mesmo tamanho da entrada, e
# escreve na saída padrão o retângulo que mudou: "x0 y0 x1 y1".

import sys

LADO = 512          # tamanho que o modelo LaMa recebe
CONTEXTO = 2.0      # a janela tem este tanto do tamanho do objeto, para a IA ver o entorno
EMENDA = 3          # largura, em pixels, da transição entre o trecho refeito e o original


def folga(area):
    """Quantos pixels crescer a área marcada, para levar junto a borda do objeto."""
    return int(round(max(4.0, min(24.0, 0.04 * area ** 0.5))))


def janela(inicio, fim, lado, limite):
    """Trecho de tamanho `lado` centrado em [inicio, fim), empurrado para dentro de [0, limite)."""
    lado = min(lado, limite)
    a = (inicio + fim) // 2 - lado // 2
    a = max(0, min(a, limite - lado))
    return a, a + lado


def preencher(sessao, pedaco, furo):
    """Refaz com a IA a parte `furo` de `pedaco` (H W 3, de 0 a 1). Devolve o pedaço inteiro."""
    import numpy as np
    from PIL import Image

    h, w = furo.shape
    lado = max(h, w)
    if h != w:
        # O modelo quer um quadrado: espelha a borda. O furo é espelhado junto, senão o
        # reflexo do objeto entraria como fundo conhecido e a IA o continuaria.
        pedaco = np.pad(pedaco, ((0, lado - h), (0, lado - w), (0, 0)), mode='symmetric')
        furo = np.pad(furo, ((0, lado - h), (0, lado - w)), mode='symmetric')

    def redimensionar(matriz, tamanho, filtro):
        canais = [Image.fromarray(matriz[..., c]).resize((tamanho, tamanho), filtro)
                  for c in range(matriz.shape[2])]
        return np.stack([np.asarray(c) for c in canais], axis=2)

    if lado != LADO:
        cor = redimensionar(pedaco, LADO, Image.BICUBIC if lado < LADO else Image.LANCZOS)
        mascara = np.asarray(Image.fromarray(furo.astype(np.float32))
                             .resize((LADO, LADO), Image.BILINEAR)) > 0.01
    else:
        cor, mascara = pedaco, furo
    cor = np.clip(cor, 0.0, 1.0).astype(np.float32)

    refeito = sessao.run(None, {
        'image': cor.transpose(2, 0, 1)[None],
        'mask': mascara.astype(np.float32)[None, None],
    })[0][0].transpose(1, 2, 0)
    if refeito.max() > 2.0:                     # este modelo responde de 0 a 255
        refeito = refeito / 255.0
    refeito = np.clip(refeito, 0.0, 1.0).astype(np.float32)

    if lado != LADO:
        refeito = redimensionar(refeito, lado, Image.BICUBIC)
    return np.clip(refeito[:h, :w], 0.0, 1.0)


def main():
    entrada, arquivo_mascara, saida, modelo = sys.argv[1:5]

    import numpy as np
    import onnxruntime as ort
    from PIL import Image
    from scipy import ndimage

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

    opcoes = ort.SessionOptions()
    opcoes.log_severity_level = 3
    sessao = ort.InferenceSession(modelo, sess_options=opcoes, providers=['CPUExecutionProvider'])

    falta = apagar.copy()
    while falta.any():
        rotulos, _ = ndimage.label(falta)
        fatias = ndimage.find_objects(rotulos)
        fy, fx = fatias[0]
        maior = max(fy.stop - fy.start, fx.stop - fx.start)
        lado = int(max(LADO, CONTEXTO * maior))
        # Janela quadrada sempre que o objeto couber: sem espelhar borda e com menos redução.
        lado = min(lado, max(min(altura, largura), maior + 16))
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
    except Exception as exc:                      # a mensagem volta para o GIMP pelo stderr
        sys.stderr.write('%s: %s\n' % (type(exc).__name__, exc))
        sys.exit(1)
