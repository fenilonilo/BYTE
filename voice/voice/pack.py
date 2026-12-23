"""One zip with the labelled clips and the steps to train a better wake word elsewhere.

python -m voice.pack [--clips DIR] [--october DIR] [--out treino-ei-byte.zip]
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tempfile
import wave
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast
from zoneinfo import ZoneInfo

from voice.config import ClipSettings
from voice.labels import LabelStore, list_clips

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from voice.labels import Label

OWNER_ZONE = ZoneInfo("America/Sao_Paulo")
NEEDED: dict[Label, int] = {"eu": 20, "nao": 10}
SPOKEN = {"eu": "era eu", "nao": "não era"}
FOLDER = {"eu": "positivos", "nao": "negativos"}
TAIL_SECONDS = {"eu": 2.0, "nao": 4.0}  # eu: the training window; a clip ends at the wake
OCTOBER = {
    "real_positive": "positivos",
    "real_negative": "negativos",
    "synth_positive": "sinteticos/positivos",
    "synth_negative": "sinteticos/negativos",
}


@dataclass(frozen=True, slots=True)
class PackSummary:
    positives: int
    negatives: int
    synthetic: int
    test_positives: int
    test_negatives: int
    missing: int


def local_day(name: str) -> str:
    """The owner's local day (ISO date) on which a clip was recorded."""
    stamp = name.rsplit("/", 1)[-1].partition("_")[0]
    at = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    return at.astimezone(OWNER_ZONE).date().isoformat()


def held_out_days(names: Iterable[str]) -> frozenset[str]:
    """The test split: the newest fifth of the distinct local days, at least one.

    Pass the clips labelled "eu" or "nao" that still exist, so every caller splits the same way.
    """
    days = sorted({local_day(name) for name in names})
    return frozenset(days[-max(1, len(days) // 5) :])


def _is_audio(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as clip:
            return clip.getnframes() > 0
    except (OSError, EOFError, wave.Error):  # a clip cut short by a power loss
        return False


def _tail(path: Path, seconds: float) -> bytes:
    with wave.open(str(path), "rb") as clip:
        params = clip.getparams()
        skip = max(0, params.nframes - int(seconds * params.framerate))
        clip.setpos(skip)
        pcm = clip.readframes(params.nframes - skip)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams(params)
        out.writeframes(pcm)
    return buffer.getvalue()


def usable(clips: Path, labels: Mapping[str, Label], purpose: str) -> dict[str, Label]:
    """The "eu" and "nao" labels whose recording is still there; ValueError when too few."""
    listed = set(list_clips(clips))
    used: dict[str, Label] = {
        name: label
        for name, label in labels.items()
        if label in NEEDED and name in listed and _is_audio(clips / name)
    }
    found = list(used.values())
    short = [
        f'{needed - found.count(label)} "{SPOKEN[label]}"'
        for label, needed in NEEDED.items()
        if found.count(label) < needed
    ]
    if short:
        raise ValueError(
            f"Faltam {' e '.join(short)} para {purpose} "
            f"(mínimo {NEEDED['eu']} e {NEEDED['nao']}, contando só gravações que ainda existem)."
        )
    return used


def _october_files(october: Path | None) -> list[tuple[Path, str]]:
    if october is None:
        return []
    for source in OCTOBER:
        if not (october / source).is_dir():
            raise ValueError(f"Pasta de outubro inválida: falta {october / source}")
    return [
        (path, f"{folder}/outubro_{path.name}")
        for source, folder in OCTOBER.items()
        for path in sorted((october / source).glob("*.wav"))
    ]


def _write(
    archive: zipfile.ZipFile,
    clips: Path,
    used: Mapping[str, Label],
    old: list[tuple[Path, str]],
) -> list[str]:
    """Add every recording and return the member names."""
    held = held_out_days(used)
    test_labels: dict[str, Label] = {}
    members: list[str] = []
    for name, label in sorted(used.items()):
        target = f"{FOLDER[label]}/{name.replace('/', '_')}"
        if local_day(name) in held:  # whole: replay needs the audio before the call
            test_labels[target] = label
            members.append(f"teste/{target}")
            archive.write(clips / name, members[-1])
        else:
            members.append(target)
            archive.writestr(target, _tail(clips / name, TAIL_SECONDS[label]))
    for path, target in old:
        members.append(target)
        archive.write(path, target)
    archive.writestr("teste/labels.json", json.dumps(test_labels, indent=1))
    return members


def build(clips: Path, labels: Mapping[str, Label], october: Path | None, out: Path) -> PackSummary:
    """Write the training zip (0600), or raise ValueError and leave no file."""
    used = usable(clips, labels, "montar o pacote")
    old = _october_files(october)
    missing = sum(label in NEEDED and name not in used for name, label in labels.items())
    handle, temporary = tempfile.mkstemp(dir=out.parent, prefix=out.name, suffix=".tmp")  # 0600
    try:
        with os.fdopen(handle, "wb") as raw, zipfile.ZipFile(raw, "w") as archive:
            members = _write(archive, clips, used, old)
            archive.writestr("labels.json", json.dumps(dict(labels), indent=1))
            archive.writestr("LEIA-ME.md", README)
        Path(temporary).replace(out)
    finally:
        Path(temporary).unlink(missing_ok=True)

    def count(folder: str) -> int:
        return sum(member.startswith(folder) for member in members)

    return PackSummary(
        positives=count("positivos/"),
        negatives=count("negativos/"),
        synthetic=count("sinteticos/"),
        test_positives=count("teste/positivos/"),
        test_negatives=count("teste/negativos/"),
        missing=missing,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m voice.pack")
    parser.add_argument("--clips", type=Path)
    parser.add_argument("--october", type=Path)
    parser.add_argument("--out", type=Path, default=Path("treino-ei-byte.zip"))
    args = parser.parse_args(argv)
    clips = cast("Path | None", args.clips) or ClipSettings().clip_dir
    out = cast("Path", args.out)
    try:
        labels = LabelStore(clips / "labels.json").all()
        done = build(clips, labels, cast("Path | None", args.october), out)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    sys.stdout.write(
        f"Pacote criado em {out}. Treino: {done.positives} positivos, {done.negatives} negativos, "
        f"{done.synthetic} sintéticos; teste: {done.test_positives} positivos, "
        f"{done.test_negatives} negativos. "
        f"Gravações marcadas que já não existem: {done.missing}.\n"
    )


README = r"""# Treinar um "Ei Byte" melhor no notebook

Este pacote tem gravações de dentro de casa. Não envie para ninguém e apague quando terminar.

| Pasta | O que tem |
|---|---|
| `positivos/` | você chamando (os últimos 2 s) e as gravações de outubro |
| `negativos/` | o que não era você (os últimos 4 s) e as de outubro |
| `sinteticos/` | vozes sintéticas de outubro (não existe se o pacote saiu sem outubro) |
| `teste/` | os dias mais recentes, inteiros. Nunca treine com eles |

## 0. Preparar (PowerShell)

Na pasta onde está o zip:

```powershell
Expand-Archive treino-ei-byte.zip $HOME\byte-treino
git clone <URL do seu repositório> $HOME\BYTE
```

## 1. Plano A: TaterTotterson/microWakeWord-Trainer-Nvidia-Docker

Windows e uma placa de 8 GB **não são confirmados** para esse treinador. Se não funcionar, vá para
o plano B.

1. Instale o Docker Desktop (com WSL 2) e o driver da NVIDIA.
2. Abra o README do projeto no GitHub e copie a linha `docker run` atual. Nela, garanta:
   - `--gpus all --shm-size=8g`
   - `-p 127.0.0.1:8789:8789` (a porta web só para este computador)
   - um volume em `/data`
   - `--name byte-treinador`
3. Com o contêiner rodando, copie as gravações:

```powershell
docker cp $HOME\byte-treino\positivos\. byte-treinador:/data/personal_samples/
docker cp $HOME\byte-treino\negativos\. byte-treinador:/data/negative_samples/
```

4. Abra `http://127.0.0.1:8789`, use a frase `Ei Byte`, idioma português, e treine.
5. Ele gera um `.tflite` (para o ESP32) e um `.oww.onnx` (para o servidor e o painel).

## 2. Plano B: voice/training/wakeword_train.py

É o mesmo treino do modelo atual. O passo a passo está em `docs/VOICE.md`, na seção
`Training the "Ei Byte" wake word` (comandos para o Git Bash). Antes do `prepare`, copie o pacote
para `voice/training/data/`:

```powershell
cd $HOME\BYTE\voice\training
mkdir -Force data\real_positive, data\real_negative, data\synth_positive, data\synth_negative
copy $HOME\byte-treino\positivos\* data\real_positive
copy $HOME\byte-treino\negativos\* data\real_negative
copy $HOME\byte-treino\sinteticos\positivos\* data\synth_positive
copy $HOME\byte-treino\sinteticos\negativos\* data\synth_negative
```

Se a pasta `sinteticos/` não existir, pule as duas últimas linhas `copy` e gere as vozes com
`python wakeword_clips.py`. O plano B gera só o `.onnx`, sem `.tflite`.

## 3. Provar que o novo é melhor

Uma vez só, instale o cliente de voz no notebook:

```powershell
cd $HOME\BYTE\voice
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ..\backend -e .
pip install --no-deps openwakeword
pip install onnxruntime tqdm scikit-learn requests
python -c "import openwakeword; openwakeword.utils.download_models()"
```

Depois rode com o modelo atual e com o novo, e compare as duas linhas. Troque `NOVO.onnx` pelo
caminho do modelo que você treinou:

```powershell
$teste = "$HOME\byte-treino\teste"
python -m voice.replay $teste $teste\labels.json --model models\ei_byte.onnx
python -m voice.replay $teste $teste\labels.json --model NOVO.onnx
```

Fique com o novo **só se** ele não perder mais chamadas suas e abrir menos conversas falsas.

## 4. Onde vão os arquivos

1. Renomeie o `.oww.onnx` (ou o `.onnx` do plano B) para `ei_byte.onnx`.
2. Copie para `voice/models/ei_byte.onnx` e para `frontend/models/ei_byte.onnx`, e faça o commit
   e o push pelo notebook.
3. Guarde o `.tflite`: é para o firmware do ESP32, que é alterado numa sessão do servidor.
4. Apague `$HOME\byte-treino`, o zip e as cópias dentro do treinador.
5. Em `voice/training/data/`, apague **somente** o que veio deste pacote: os arquivos que começam
   com `outubro_`, `near_` ou uma data (como `20261119T180005Z_`). Todos os outros são gravações
   originais suas, talvez a única cópia: **não apague**.
"""


if __name__ == "__main__":
    main()
