"""The file of the collection (``collection_postman``) beside the CSV of the accepted set, and what the report says of it.  The file is derived from the accepted document,
outside the receipt of the bundle and outside the record of the accepted set.  It is named as the package's only where its bytes are those the code builds anew; what else
lies under its name — other bytes, a link — is left as it is.  A failure here never stops a run: it is the kind of the error in the report, without its words."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from tools import confined_output
from tools.collection_postman import ONLY_STAND, WARNING, build, delete_lines, render
from tools.names import plural

SHARE = 40  # percent of the steps of the accepted set that must have a request for a file to be written


def file_name(document: Mapping[str, Any]) -> str:
    return f"{document['document_id']}.r{document['revision']}.postman.json"


def collection(project: Path, root: Path, published: Path, document: Mapping[str, Any], mark: Any = False) -> dict[str, Any]:
    """Write the collection of the accepted *document* into *published* where nothing lies under its name, and answer what to say of it: ``{}`` — no step has a request;
    ``{"share": [requests, steps]}`` — too few have one and no file is made; ``{"file": …}`` with the numbers; ``{"foreign": name}``; ``{"failed": name, "code": …}``."""
    name = None
    try:
        name = file_name(document)
        built, totals = build(document, mark)
        requests, steps = totals["requests"], totals["steps"]
        if not requests:
            return {}
        if requests * 100 < SHARE * steps:
            return {"share": [requests, steps]}
        data, path = render(built), published / name
        try:
            confined_output.create_confined_bytes_exclusive(project, root, path, data)  # never over a file that is there, one of a moment ago too
        except Exception:  # whatever stopped the write, what lies under the name decides
            if not os.path.lexists(path):  # nothing lies under the name: the write itself failed
                raise
    except Exception as error:  # noqa: BLE001  # the file is beside the set: whatever fails here, the run goes on
        return {"failed": name, "code": type(error).__name__}
    try:
        lies = confined_output.read_confined_bytes(project, root, path)
    except (OSError, ValueError):
        lies = None
    if lies != data:
        return {"foreign": name}
    return {"file": name, "requests": requests, "steps": steps, "deletes": totals["deletes"], "ready_deletes": totals["ready_deletes"], "delete_cases": totals["delete_cases"],
            "scheme": any(row["key"] == "auth_scheme" for row in built["variable"])}


def lines(found: Mapping[str, Any] | None, *, chosen: bool = False) -> list[str]:
    """The bullets of «Файлы для работы» about the collection, of what ``collection`` answered; *chosen* — the person has taken cases out of the file for Zephyr."""
    if not found:
        return []
    if "share" in found:
        requests, steps = found["share"]
        return [f"- Файл для Postman и Insomnia не создан: запрос есть у {requests} {plural(requests, 'шага', 'шагов', 'шагов')} из {steps}."]
    if "foreign" in found and found.get("other_version"):  # a later version builds other bytes: nobody has to have touched the file
        return [f"- Коллекция для Postman и Insomnia: published/{found['foreign']} — её записала другая версия пакета, нынешняя собрала бы её иначе. Если вы файл не меняли, им можно пользоваться.",
                f"- {ONLY_STAND}", f"- {WARNING}."]
    if "foreign" in found:
        return [f"- Файл published/{found['foreign']} не тот, что строит пакет: не импортируйте его. Удалите или переименуйте."]
    if "failed" in found:
        return [f"- Файл для Postman и Insomnia не записан (код {found['code']}): остальные файлы набора на месте."]
    requests, steps = found["requests"], found["steps"]
    rest = "; остальные — в описании своей папки, сделайте их вручную" if requests < steps else ""
    scheme = ", а в auth_scheme — слово перед токеном с пробелом, как в документе (бывает «Bearer » или «Token »)" if found["scheme"] else ""
    said = [f"- Коллекция для Postman и Insomnia: published/{found['file']} — запросы у {requests} из {steps} шагов{rest}. Импортируйте файл и запускайте по папке кейса (Runner); "
            f"пакет его не запускает. Адрес стенда впишите в переменную base_url{scheme}.",
            f"- {' '.join([ONLY_STAND, *delete_lines(found['deletes'], found['ready_deletes'], found['delete_cases'])])}",
            f"- {WARNING}."]
    if chosen:
        said.append("- В коллекции все принятые кейсы: выбор кейсов на неё не действует.")
    return said
