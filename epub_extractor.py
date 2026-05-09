import logging
from pathlib import Path
import zipfile
from xml.etree import ElementTree
import os
from collections import defaultdict
from typing import Optional, List

# Set up logging
logging.basicConfig(level=logging.INFO)

class EpubExtractor:
    def __init__(self, epub_path: str):
        self.epub_path = Path(epub_path)
        self.output_folder = self.create_output_folder()

    def create_output_folder(self) -> Path:
        """Creates an output folder based on the epub file name."""
        books_folder = Path("books")
        books_folder.mkdir(exist_ok=True)

        epub_folder_name = "".join([c for c in self.epub_path.stem if c.isalpha() or c.isdigit() or c==' ']).rstrip()
        epub_folder = books_folder / epub_folder_name
        epub_folder.mkdir(exist_ok=True)

        return epub_folder

    # ------------------------
    # OPF discovery and parsing
    # ------------------------
    def _find_opf_via_container(self, myzip: zipfile.ZipFile) -> Optional[str]:
        """Locate the OPF path using META-INF/container.xml (official EPUB mechanism).

        Returns the OPF path inside the ZIP, or None if not found/parsable.
        """
        container_path = "META-INF/container.xml"
        if container_path not in myzip.namelist():
            return None
        try:
            with myzip.open(container_path) as f:
                tree = ElementTree.parse(f)
            # container.xml uses the container namespace
            root = tree.getroot()
            # Namespace urn is common but we don't need to bind it if we search by tag suffix
            # We'll look for any element ending in 'rootfile' and read its 'full-path' attribute.
            for elem in root.iter():
                if elem.tag.endswith("rootfile"):
                    full_path = elem.attrib.get("full-path")
                    if full_path:
                        return full_path
        except Exception as e:
            logging.warning(f"Failed to parse container.xml: {e}")
        return None

    def _fallback_find_any_opf(self, myzip: zipfile.ZipFile) -> Optional[str]:
        """Best-effort fallback: return the first .opf found in the archive."""
        for name in myzip.namelist():
            if name.lower().endswith(".opf"):
                return name
        return None

    def _parse_spine_order(self, myzip: zipfile.ZipFile, opf_path: str) -> List[str]:
        """Parse manifest and spine from the OPF and return the ordered list of HREFs.

        - Resolves itemrefs from the spine to manifest items (idref -> href).
        - Returns HREFs as paths relative to the OPF directory.
        """
        try:
            with myzip.open(opf_path) as f:
                tree = ElementTree.parse(f)
        except Exception as e:
            logging.warning(f"Failed to parse OPF '{opf_path}': {e}")
            return []

        opf_dir = str(Path(opf_path).parent).replace("\\", "/")
        if opf_dir == ".":
            opf_dir = ""

        ns_opf = "{http://www.idpf.org/2007/opf}"

        # Build id -> href map from manifest
        id_to_href = {}
        for item in tree.findall(f".//{ns_opf}item"):
            item_id = item.attrib.get("id")
            href = item.attrib.get("href")
            if item_id and href:
                id_to_href[item_id] = href

        # Spine order via itemref @idref
        ordered_hrefs: List[str] = []
        for itemref in tree.findall(f".//{ns_opf}spine/{ns_opf}itemref"):
            ref = itemref.attrib.get("idref")
            if not ref:
                continue
            href = id_to_href.get(ref)
            if not href:
                continue
            # Resolve relative path against OPF directory
            resolved = f"{opf_dir}/{href}" if opf_dir else href
            ordered_hrefs.append(resolved)

        return ordered_hrefs

    def build_files_order(self, myzip: zipfile.ZipFile) -> None:
        """Build files_order.txt using the OPF spine order.

        Fallbacks:
        - If container.xml/OPF/spine is missing, fall back to a simple
          list of HTML/XHTML files in archive order.
        - We write relative paths (including subfolders) to preserve
          structure and avoid filename collisions.
        """
        # Prefer official container.xml
        opf_path = self._find_opf_via_container(myzip)
        if not opf_path:
            logging.info("container.xml not found or invalid; falling back to first .opf")
            opf_path = self._fallback_find_any_opf(myzip)

        ordered_paths: List[str] = []
        if opf_path:
            ordered_paths = self._parse_spine_order(myzip, opf_path)

        # If we couldn't parse a spine order, fallback to any html/xhtml files
        if not ordered_paths:
            logging.info("Spine order not found; falling back to archive HTML order")
            for name in myzip.namelist():
                lower = name.lower()
                if lower.endswith(".xhtml") or lower.endswith(".html") or lower.endswith(".htm"):
                    ordered_paths.append(name)

        # Normalize to POSIX-style relative paths and filter extensions
        norm_paths: List[str] = []
        for p in ordered_paths:
            # Normalize and ensure forward slashes
            norm = str(Path(p)).replace("\\", "/")
            if norm.lower().endswith((".xhtml", ".html", ".htm")):
                norm_paths.append(norm)

        self.save_order_to_file(norm_paths)

    def extract_xhtml_files(self) -> None:
        """Extracts all .xhtml and .html files from the EPUB archive.

        Now preserves the internal folder structure of the EPUB to avoid
        filename collisions and keep paths consistent with files_order.txt.
        """
        with zipfile.ZipFile(self.epub_path, 'r') as myzip:
            for file in myzip.namelist():
                lower = file.lower()
                if lower.endswith('.xhtml') or lower.endswith('.html') or lower.endswith('.htm'):
                    with myzip.open(file) as content_file:
                        content = content_file.read()

                    # Preserve relative path (directories) under output_folder
                    output_file_path = self.output_folder / Path(file)
                    output_file_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(output_file_path, 'wb') as new_file:
                        new_file.write(content)
                    logging.info(f"Extracted file: {output_file_path}")

    def save_order_to_file(self, files_order: list) -> None:
        """Saves the order of XHTML and HTML files to a text file."""
        self.output_folder.mkdir(parents=True, exist_ok=True)
        order_file_path = self.output_folder / "files_order.txt"
        with open(order_file_path, 'w') as order_file:
            for file in files_order:
                # Write relative paths as-is to preserve structure
                order_file.write(str(file).replace("\\", "/") + "\n")
        logging.info(f"Files order saved to {order_file_path}")

def extract(epub_path):
    epub_path = Path(epub_path)
    if epub_path.is_dir():
        for epub_file in epub_path.glob('*.epub'):
            print(f"Extracting {epub_file}")
            extractor = EpubExtractor(epub_file)
            with zipfile.ZipFile(epub_file, 'r') as myzip:
                # Build files_order.txt based on OPF spine (with fallbacks)
                extractor.build_files_order(myzip)
            extractor.extract_xhtml_files()
    elif epub_path.is_file():
        print(f"Extracting {epub_path}")
        extractor = EpubExtractor(epub_path)
        with zipfile.ZipFile(epub_path, 'r') as myzip:
            extractor.build_files_order(myzip)
        extractor.extract_xhtml_files()
    else:
        print(f"Invalid path: {epub_path}")
