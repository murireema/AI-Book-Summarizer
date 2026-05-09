import os
import re
from pathlib import Path
from typing import List

# Prefer BeautifulSoup for robust HTML cleanup
try:
    from bs4 import BeautifulSoup
    _BS4_AVAILABLE = True
except Exception:
    BeautifulSoup = None  # type: ignore
    _BS4_AVAILABLE = False

class EpubProcessor:
    def __init__(self, base_path, character_limit=350000):
        self.base_path = Path(base_path)
        self.order_file = self.base_path / "files_order.txt"
        self.order = self.read_order_file()
        self.character_limit = character_limit

    def read_order_file(self):
        with open(self.order_file, 'r', encoding='utf-8') as file:
            order = file.readlines()
        return [x.strip() for x in order]

    def clean_html_content(self, html: str) -> str:
        """Return clean plain text from HTML/XHTML using BeautifulSoup.

        - Removes scripts/styles and comments.
        - Inserts newlines between structural blocks to preserve readability.
        - Collapses excessive blank lines.

        Falls back to a simple regex-based strip if BeautifulSoup is unavailable.
        """
        if _BS4_AVAILABLE and BeautifulSoup is not None:
            # Try lxml parser first for robustness; fallback to html.parser
            parser_candidates = ["lxml", "html.parser"]
            soup = None
            for parser in parser_candidates:
                try:
                    soup = BeautifulSoup(html, parser)
                    break
                except Exception:
                    soup = None
            if soup is None:
                # Last resort: return a crude regex-clean
                return self._regex_fallback_clean(html)

            # Remove unwanted elements completely
            for tag in soup(["script", "style"]):
                tag.decompose()

            # Replace <br> with line breaks to keep paragraph structure
            for br in soup.find_all("br"):
                br.replace_with("\n")

            # Ensure headings/paragraphs/list items are separated by newlines
            for tag_name in ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li"]:
                for tag in soup.find_all(tag_name):
                    if tag.string is None:
                        # Ensure a trailing newline if not already there
                        if not (tag.text.endswith("\n")):
                            tag.append("\n")

            # Extract text with newlines
            text = soup.get_text(separator="\n", strip=True)
            # Normalize whitespace: collapse 3+ newlines to 2, strip trailing spaces
            # First, normalize Windows/Mac newlines
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            # Collapse multiple blank lines
            text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
            # Strip trailing spaces on each line
            lines = [ln.rstrip() for ln in text.split("\n")]
            # Drop leading/trailing empty lines
            while lines and not lines[0].strip():
                lines.pop(0)
            while lines and not lines[-1].strip():
                lines.pop()
            return "\n".join(lines)

        # Fallback (should rarely be used if requirements are installed)
        return self._regex_fallback_clean(html)

    def _regex_fallback_clean(self, html: str) -> str:
        """Very simple HTML stripper as a fallback when BeautifulSoup is unavailable."""
        html = re.sub(r"<style.*?>.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
        html = re.sub(r"<script.*?>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
        html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
        html = html.replace("<br>", "\n").replace("<br/>", "\n").replace("<br />", "\n")
        text = re.sub(r"<[^>]+>", "", html)
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
        lines = [ln.rstrip() for ln in text.split("\n")]
        return "\n".join([ln for ln in lines if ln.strip()])

    def process_files(self):
        processed_files = []
        skipped_files = []
        copyright_keywords = [
            "copyright", "all rights reserved",
            "ISBN", "Library of Congress"
        ]
        # Keywords de whitelist: secciones válidas aunque sean cortas
        whitelist_keywords = [
            "foreword", "preface", "acknowledgments", "acknowledgements",
            "introduction", "prologue", "part"
        ]
        for rel_path in self.order:
            # Support relative paths (with subfolders) as written by epub_extractor
            full_file_path = self.base_path / rel_path
            if full_file_path.is_file():
                with open(full_file_path, 'r', encoding='utf-8', errors='replace') as file:
                    file_content = file.read()

                    # Clean HTML to readable plain text (no more skipping based on HTML ratio)
                    cleaned_content = self.clean_html_content(file_content)
                    lines = cleaned_content.split('\n')
                    non_empty_lines = [line for line in lines if line.strip() != '']

                    # Detectar whitelist por nombre de archivo
                    file_name_lower = Path(rel_path).name.lower()
                    is_whitelisted = any(k in file_name_lower for k in whitelist_keywords)

                    # Skip likely copyright pages
                    if any(keyword in cleaned_content.lower() for keyword in copyright_keywords):
                        print(f"File {rel_path} detected as a copyright page, skipping.")
                        skipped_files.append(full_file_path)
                        continue

                    # Skip very short or low-density pages (likely index/footnote),
                    # salvo que estén en whitelist (p.ej., foreword/preface/part)
                    avg_len = (sum(len(line) for line in non_empty_lines) / len(non_empty_lines)) if non_empty_lines else 0
                    if (not is_whitelisted) and (len(non_empty_lines) < 2 or avg_len < 15):
                        print(f"File {rel_path} seems to be an index or footnote, skipping.")
                        skipped_files.append(full_file_path)
                        continue

                    # Write output mirroring the source relative path (change extension to .txt)
                    output_rel = Path(rel_path).with_suffix('.txt')
                    output_file = self.base_path / output_rel
                    output_file.parent.mkdir(parents=True, exist_ok=True)
                    with open(output_file, 'w', encoding='utf-8') as txt_file:
                        txt_file.write(cleaned_content)
                    # Store path relative to base for files_order update
                    processed_files.append(str(output_rel).replace('\\', '/'))
                    print(f"Processed {rel_path} -> {output_rel}")

                # Remove the original file after processing
                try:
                    full_file_path.unlink()
                except PermissionError as e:
                    print(f"Error deleting file {full_file_path}: {e}")
            else:
                print(f"File {rel_path} not found, skipping.")
                skipped_files.append(full_file_path)
        
        # Remove skipped files
        for file_path in skipped_files:
            try:
                file_path.unlink()
            except PermissionError as e:
                print(f"Error deleting skipped file {file_path}: {e}")

        # Update files_order.txt with processed files only
        with open(self.order_file, 'w', encoding='utf-8') as order_file:
            for file in processed_files:
                order_file.write(file + "\n")
        return processed_files

def process_epub(book_path, character_limit):
    book_path = Path(book_path)
    if book_path.is_dir():
        print(f"----Processing files in {book_path}----")
        processor = EpubProcessor(book_path, character_limit)
        processor.process_files()
