"""Скачать доступные PDF из article_texts.csv. Повторный запуск сохраняет готовые файлы."""
import csv
import argparse
from html import escape
from urllib.parse import quote
import xml.etree.ElementTree as ET
import hashlib
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "pdf"
INBOX = OUT / "inbox"
EXTRA = {
    "7": ["https://oulurepo.oulu.fi/bitstream/handle/10024/32934/nbnfi-fe2020111890961.pdf?isAllowed=y&sequence=1"],
    "21": ["https://vestnik.kuzstu.ru/index.php?id=4446&page=article"],
    "26": ["https://espace.curtin.edu.au/handle/20.500.11937/95163"],
    "46": ["https://www.tandfonline.com/doi/full/10.1080/17480930.2024.2335709"],
    "47": ["https://www.researchgate.net/publication/profile/Nelson-Morales-Varela-2/publication/367377576_Optimal_mining_cut_definition_and_short-term_open_pit_production_scheduling_under_geological_uncertainty/links/63d19dfbd9fb5967c204dacb/Optimal-mining-cut-definition-and-short-term-open-pit-production-scheduling-under-geological-uncertainty.pdf"],
    "И15": ["https://doi.org/10.1016/j.cor.2024.106815"],
    "И19": ["https://journals.eco-vector.com/2073-3909/article/viewFile/628971/144475"],
}


def repositories(num, source):
    doi = {"И15": "10.1016/j.cor.2024.106815"}.get(num, source.partition("doi.org/")[2])
    if not doi:
        return []
    api = "https://api.openalex.org/works/https://doi.org/" + doi + "?select=locations"
    links = []
    try:
        with urlopen(api, timeout=12) as response:
            locations = json.load(response).get("locations") or []
        links.extend(loc["pdf_url"] for loc in locations if loc.get("is_oa") and loc.get("pdf_url"))
    except (OSError, ValueError):
        pass
    try:
        api = "https://api.openaire.eu/search/publications?doi=" + quote(doi, safe="")
        with urlopen(api, timeout=15) as response:
            doc = ET.fromstring(response.read(4000000))
        for node in doc.findall(".//{*}instance"):
            for entry in node.findall(".//{*}url"):
                href = (entry.text or "").strip()
                if href.startswith("https://") and re.search(r"\.pdf|/pdf(?:$|/)|/bitstream/", href, re.I):
                    links.append(href)
    except (OSError, ValueError, ET.ParseError):
        pass
    return links


def norm(s):
    return re.sub(r"[\W_]+", "", s.lower().replace("ё", "е"))


def import_files(rows):
    for path in INBOX.iterdir():
        if not path.is_file() or path.suffix.lower() != ".pdf":
            continue
        try:
            result = subprocess.run(["pdftotext", "-l", "2", "-enc", "UTF-8", path, "-"],
                                    capture_output=True, timeout=60, check=True)
            body = norm(result.stdout.decode("utf8", "ignore"))
            matches = [r for r in rows if norm(r[2]) in body[:5000]]
            if norm("Stratified Deposit Production Schedule Optimisation Considering In-Pit Dumping and Haul Road Selection") in body:
                page = subprocess.run(["pdftotext", "-f", "87", "-l", "87", path, "-"],
                                      capture_output=True, timeout=30, check=True)
                chapter = norm(page.stdout.decode("utf8", "ignore"))
                matches = [r for r in rows if r[0] == "26" and norm(r[2]) in chapter[:500]]
            if len(matches) != 1:
                print("Требуется ручная сверка:", path.name)
                continue
            row = matches[0]
            dest = OUT / (row[1] + ".pdf")
            if not dest.exists():
                check(path, row[2], row[5])
                shutil.copyfile(path, dest)
                print("Импорт:", path.name, "→", dest.name)
                yield row[0], path.name
        except (OSError, subprocess.SubprocessError) as exc:
            print(path.name, exc)


def missing_page(rows):
    parts = ['<!doctype html><html lang="ru"><meta charset="utf-8">',
             '<title>Недостающие публикации</title>',
             '<style>body{font:17px/1.5 system-ui;max-width:880px;margin:4% auto;padding:12px}a{color:#05669a}li{margin:18px 0}</style>',
             '<h1>Недостающие публикации</h1>',
             '<p>Сохраните статьи в <code>data/pdf/inbox/</code> под любыми именами. Из корня проекта выполните <code>python3 data/download_pdfs.py --offline</code>. Для [26] можно сохранить диссертацию целиком.</p>',
             '<p>Тип ссылки отражает материалы, найденные при поиске. Доступ с вашего устройства зависит от сайта.</p>']
    groups = [
        ("Прямые ссылки на PDF", ["46", "7", "И19", "26"]),
        ("КузГТУ · при загрузке возникла ошибка сертификата", ["21", "41"]),
        ("Копии на ResearchGate и рукопись на SSRN", ["47", "3", "И15"]),
        ("Неполный доступ или запрос авторам", ["14", "15", "28", "29", "9"]),
    ]
    order = {n: (idx, j) for idx, (_, nums) in enumerate(groups) for j, n in enumerate(nums)}
    current = None
    for num, key, title, status, url, source, note in sorted(rows, key=lambda r: order.get(r[0], (99, 0))):
        if (OUT / (key + ".pdf")).exists():
            continue
        group = order.get(num, (99, 0))[0]
        if group != current:
            if current is not None:
                parts.append('</ul>')
            current = group
            heading = groups[group][0] if group < len(groups) else "Другие работы"
            parts.append(f'<h2>{heading}</h2><ul>')
        if group in (0, 1):
            status = "PDF" if num != "26" else "Диссертация, PDF · с. 87–102 файла"
        if num == "7":
            url = EXTRA["7"][0]
        if num == "46":
            note = "Статья открытого доступа. Если PDF не загружается, используйте страницу издателя."
        links = [(status, url), ("Источник", source)]
        if num in ("21", "41", "И19"):
            links.insert(0, ("Поиск в КиберЛенинке", "https://cyberleninka.ru/search?q=" + quote(title)))
        if num == "7":
            links.insert(0, ("Репозиторий Оулу", "https://oulurepo.oulu.fi/handle/10024/32934"))
        if num == "26":
            links.insert(0, ("Версия на SSRN", "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4652996"))
        if num == "И19":
            links.append(("SciUp", "https://sciup.org/vybor-i-obosnovanie-raspolozhenija-kamer-sistemy-krugovogo-obzora-na-bespilotnyj-140303635"))
        parts.append(f'<li><b>[{escape(num)}] {escape(title)}</b><br>{escape(note)}<br>')
        parts.append(" · ".join(f'<a href="{escape(u)}" target="_blank" rel="noopener">{escape(label)}</a>'
                                for label, u in links))
        parts.append('</li>')
    parts.append('</ul>' if current is not None else '<p>Все файлы в наличии.</p>')
    (OUT / "missing.html").write_text("\n".join(parts) + "</html>", encoding="utf-8")


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("name") == "citation_pdf_url":
            self.urls.insert(0, a.get("content"))
            self.citation = a.get("content")
        if tag == "a":
            href = a.get("href") or ""
            if re.search(r"\.pdf(?:$|\?)|/pdf$|/Delivery\.cfm", href, re.I):
                self.urls.append(href)


def check(path, title, source):
    if source.endswith("2025-1-36-39") and hashlib.sha256(path.read_bytes()).hexdigest() == (
        "83cffe0c65aee9cfa7f5d28a47e6ee91c924ab045b79067bd5bd6496f8add361"
    ):
        return "Визуально сверены заглавие, автор и DOI"
    if shutil.which("pdfinfo"):
        subprocess.run(["pdfinfo", path], stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, check=True, timeout=30)
    if not shutil.which("pdftotext"):
        return "Сверить название вручную"
    result = subprocess.run(["pdftotext", "-enc", "UTF-8", path, "-"],
                            capture_output=True, timeout=60)
    body = norm(result.stdout.decode("utf8", "ignore"))
    if norm(title) in body:
        return "Заглавие найдено в тексте"
    if "doi.org/" in source and norm(source.split("doi.org/")[1]) in body:
        return "Найден DOI, сверить заглавие"
    return "Сверить название вручную"


def download(row, previous):
    num, key, title, status, url, source, _ = row
    target = OUT / (key + ".pdf")
    if target.exists():
        old = previous.get(num)
        return check(target, title, source), target.name, old[4] if old and old[3] else url
    queue = [*EXTRA.get(num, []), url]
    if "www.mdpi.com/" in url:
        queue.insert(0, url + "/pdf")
    if num == "30":
        queue.append("https://mining-media.ru/images/2025/fbook/04mm25/mi_4_2025_mmd.pdf")
    if "researchgate.net" in url or status in ("Частично", "Запрос") or num in EXTRA or "kuzstu.ru" in url:
        queue.append(source)
    queue.append(None)
    seen = set()
    errors = []
    error = "Нет ссылки PDF"
    while queue and len(seen) < 10:
        item = queue.pop(0)
        if item is None:
            queue.extend(repositories(num, source))
            continue
        link = item.split("#")[0]
        if link in seen or urlsplit(link).scheme != "https":
            continue
        seen.add(link)
        temp = None
        try:
            request = Request(link, headers={"User-Agent": "DissertationBibliography/1.0"})
            with urlopen(request, timeout=35) as response:
                first = response.read(1024)
                if b"%PDF-" not in first:
                    parser = Links()
                    parser.feed((first + response.read(4000000)).decode("utf8", "ignore"))
                    for href in parser.urls:
                        if href:
                            candidate = urljoin(response.url, href)
                            marker = {"И15": "4408257", "30": "61-70.pdf"}.get(
                                num, urlsplit(url).path.rstrip("/").split("/")[-1])
                            if (urlsplit(candidate).hostname == urlsplit(response.url).hostname
                                    and (href == getattr(parser, "citation", None)
                                         or marker and marker in candidate
                                         or (num == "26" and "/95163/" in candidate))):
                                queue.append(candidate)
                    error = "Страница без доступного PDF"
                    continue
                with NamedTemporaryFile(dir=OUT, delete=False) as f:
                    temp = Path(f.name)
                    f.write(first)
                    shutil.copyfileobj(response, f)
            with temp.open("rb") as f:
                f.seek(max(0, temp.stat().st_size - 4096))
                if b"%%EOF" not in f.read():
                    raise ValueError("Неполный PDF")
            note = check(temp, title, source)
            if note.startswith("Сверить") and shutil.which("pdftotext"):
                error = "Не удалось подтвердить публикацию"
                continue
            temp.rename(target)
            return note, target.name, link
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            error = str(exc)
        finally:
            errors.append(f"{urlsplit(link).hostname}: {error}")
            if temp:
                temp.unlink(missing_ok=True)
    return " | ".join(dict.fromkeys(errors)) or error, "", url


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="Импорт локальных PDF без сетевых запросов")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    INBOX.mkdir(exist_ok=True)
    with (ROOT / "article_texts.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.reader(f, delimiter=";"))[1:]
    report = OUT / "status.csv"
    previous = {}
    if report.exists():
        with report.open(encoding="utf-8-sig") as f:
            previous = {r[0]: r for r in csv.reader(f, delimiter=";") if len(r) == 5}
    imported = dict(import_files(rows))
    missing_page(rows)
    pending = OUT / "status.csv.part"
    with pending.open("w", encoding="utf-8-sig", newline="") as log:
        writer = csv.writer(log, delimiter=";")
        writer.writerow(["№", "Название", "Результат", "Файл", "URL"])
        count = 0
        for row in rows:
            if args.offline and not (OUT / (row[1] + ".pdf")).exists():
                writer.writerow(previous.get(row[0], [row[0], row[2], "Нет файла", "", row[4]]))
                continue
            note, filename, link = download(row, previous)
            if row[0] in imported:
                link = "inbox/" + imported[row[0]]
            if not filename and "Operation not permitted" in note and row[0] in previous:
                writer.writerow(previous[row[0]])
                print(row[0], "Сеть недоступна, сохранена предыдущая запись")
                continue
            count += bool(filename)
            writer.writerow([row[0], row[2], note, filename, link])
            log.flush()
            print(row[0], filename, note, flush=True)
    pending.replace(report)
    missing_page(rows)
    print(f"Файлов в наличии: {count} из {len(rows)}")
