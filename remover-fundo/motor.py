# Motor do plugin "Remover fundo" do GIMP.
# Roda fora do GIMP, no ambiente Python que tem o rembg instalado:
#     python motor.py entrada.png saida.png [modelo]
# Grava em saida.png a imagem recortada (o canal alfa é a máscara do assunto).

import sys

# Limpeza da máscara: opacidade abaixo de PISO vira transparente e acima de TETO vira
# opaca; o meio é mantido, para a borda continuar suave.
PISO = 0.20
TETO = 0.90


def limpar_mascara(alfa):
    """Tira as manchas semitransparentes que o modelo deixa no fundo.
    `alfa` é uma matriz float de 0 a 1; devolve outra do mesmo formato."""
    import numpy as np
    from scipy import ndimage

    limpa = np.clip((alfa - PISO) / (TETO - PISO), 0.0, 1.0)

    # Mantém só as regiões firmes de tamanho relevante (o assunto) e uma faixa em volta
    # delas, onde fica a borda suave; ilhas soltas no fundo somem.
    firme = alfa > 0.5
    rotulos, quantidade = ndimage.label(firme)
    if quantidade == 0:
        return limpa
    areas = ndimage.sum(firme, rotulos, index=np.arange(1, quantidade + 1))
    minimo = max(areas.max() * 0.02, firme.size * 0.0005)
    manter = np.isin(rotulos, np.flatnonzero(areas >= minimo) + 1)
    faixa = max(3, int(round(min(alfa.shape) * 0.02)))
    perto = ndimage.binary_dilation(manter, iterations=faixa)
    limpa[~perto] = 0.0
    return limpa


def main():
    entrada, saida = sys.argv[1], sys.argv[2]
    modelo = sys.argv[3] if len(sys.argv) > 3 else 'isnet-general-use'

    import numpy as np
    from PIL import Image
    from rembg import new_session, remove

    imagem = Image.open(entrada).convert('RGB')
    sessao = new_session(modelo)
    mascara = remove(imagem, session=sessao, only_mask=True)

    alfa = np.asarray(mascara.convert('L'), dtype=np.float32) / 255.0
    alfa = limpar_mascara(alfa)
    recorte = imagem.convert('RGBA')
    recorte.putalpha(Image.fromarray((alfa * 255.0 + 0.5).astype(np.uint8), 'L'))
    recorte.save(saida)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:                      # a mensagem volta para o GIMP pelo stderr
        sys.stderr.write('%s: %s\n' % (type(exc).__name__, exc))
        sys.exit(1)
