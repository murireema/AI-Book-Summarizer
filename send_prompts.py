import os
import time
import re
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv

class PromptProcessor:
    def __init__(self, book_path, api_key, model="gpt-4o-mini", output_max_tokens=None, request_delay_sec=0.0, responses_dir_override: str | None = None):
        self.book_path = Path(book_path)
        self.order_file = self.book_path / "files_order.txt"
        self.base_prompt_file = "base_prompt.txt"
        self.responses_dir = Path(responses_dir_override) if responses_dir_override else (self.book_path / "responses")
        self.responses_dir.mkdir(exist_ok=True)
        self.client = OpenAI(api_key=api_key)
        self.base_prompt = self.read_base_prompt()
        # Config params
        self.model = model
        # Safety/output controls
        self.output_max_tokens = output_max_tokens if output_max_tokens is not None else int(os.getenv("OPENAI_OUTPUT_MAX_TOKENS", "900"))
        self.request_delay_sec = request_delay_sec if request_delay_sec is not None else float(os.getenv("OPENAI_REQUEST_DELAY_SEC", "0"))
        # Chapter filename pattern (e.g., OEBPS/ch01.txt, ch12.txt)
        self._chapter_re = re.compile(r"(^|/)(ch)(\d{1,3})\.txt$", re.IGNORECASE)

    def read_order_file(self):
        with open(self.order_file, 'r', encoding='utf-8') as file:
            order = file.readlines()
        return [x.strip() for x in order]

    def read_base_prompt(self):
        with open(self.base_prompt_file, 'r', encoding='utf-8') as file:
            base_prompt = file.read()
        return base_prompt

    def read_file_content(self, rel_path: str):
        """Read file content using a relative path from files_order.txt."""
        file_path = self.book_path / rel_path
        with open(file_path, 'r', encoding='utf-8') as file:
            content = file.read()
        return content

    def send_prompt(self, prompt):
        """Send a single prompt to the model and return string content."""
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": self.base_prompt},
                {"role": "user", "content": prompt}
            ],
            max_tokens=self.output_max_tokens
        )
        if self.request_delay_sec > 0:
            time.sleep(self.request_delay_sec)
        return response.choices[0].message.content

    def _generate(self, messages, max_tokens_override: int | None = None):
        """Low-level wrapper that returns (content, finish_reason)."""
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=max_tokens_override if max_tokens_override is not None else self.output_max_tokens,
        )
        if self.request_delay_sec > 0:
            time.sleep(self.request_delay_sec)
        choice = response.choices[0]
        content = choice.message.content or ""
        finish_reason = getattr(choice, "finish_reason", None)
        return content, finish_reason

    # (Chunking eliminado por diseño)
    
    def summarize_chapter_from_full_text(self, chapter_title: str, chapter_text: str) -> str:
        """Create a full coherent chapter summary directly from the entire chapter text."""
        user_prompt = chapter_text
        messages = [
            {"role": "system", "content": self.base_prompt},
            {"role": "user", "content": user_prompt},
        ]

        # Auto-continuación si el modelo corta por límite de tokens
        combined = []
        for _ in range(12):  # seguridad
            chunk, finish = self._generate(messages, max_tokens_override=self.output_max_tokens)
            combined.append(chunk)
            if finish != "length":
                break
            messages.extend([
                {"role": "assistant", "content": chunk},
                {"role": "user", "content": "Continúa exactamente donde lo dejaste. No repitas. Mantén estructura y coherencia."},
            ])
        return "".join(combined)


    def process_files(self):
        ordered_files = self.read_order_file()
        # Solo capítulos
        ordered_files = [p for p in ordered_files if self._chapter_re.search(p)]
        total_files = len(ordered_files)
        print(f"Processing {total_files} files...")
        
        for i, rel_path in enumerate(ordered_files, 1):
            print(f"Reading file {i}/{total_files}: {rel_path}")
            # Compute output path first to support resume (skip if exists)
            m = self._chapter_re.search(rel_path)
            if not m:
                continue
            ch_num = int(m.group(3))
            response_file = self.responses_dir / f"ch{ch_num:02d}_summary.md"
            if response_file.exists():
                print(f"Skipping {rel_path} (response already exists: {response_file})")
                continue
            content = self.read_file_content(rel_path)
            # Resumen de capítulo de texto completo
            response = self.summarize_chapter_from_full_text(
                chapter_title=f"Capítulo {ch_num:02d}",
                chapter_text=content,
            )
            response_file.parent.mkdir(parents=True, exist_ok=True)
            with open(response_file, 'w', encoding='utf-8') as file:
                file.write(response)
            print(f"Chapter summary saved to {response_file}")

        print("All files processed successfully.")

def main():
    import argparse
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("API key not found. Please set it in the .env file.")
        return

    parser = argparse.ArgumentParser(description="Summarize processed EPUB chapters (no chunking, full-text per chapter).")
    parser.add_argument("book_folder", help="Path to processed book folder (contains files_order.txt)")
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4o-mini"), help="Model name (env OPENAI_MODEL overrides default)")
    parser.add_argument("--output-max-tokens", type=int, default=None, help="Max tokens for each completion (caps output size)")
    parser.add_argument("--request-delay-sec", type=float, default=0.0, help="Delay between requests")

    args = parser.parse_args()

    processor = PromptProcessor(
        book_path=args.book_folder,
        api_key=api_key,
        model=args.model,
        output_max_tokens=args.output_max_tokens,
        request_delay_sec=args.request_delay_sec,
    )
    processor.process_files()
    print(f"Responses saved in {processor.responses_dir}")

if __name__ == '__main__':
    main()
