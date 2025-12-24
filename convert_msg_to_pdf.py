#!/usr/bin/env python3
"""
Convert MSG files to PDF format, preserving verbatim content.
Uses configuration from config.yaml file.
"""

import os
import sys
from pathlib import Path
from datetime import datetime
import logging

try:
    import yaml
    import extract_msg
    from reportlab.lib.pagesizes import letter, A4, legal
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Preformatted
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from bs4 import BeautifulSoup
except ImportError as e:
    print(f"Error: Required library not found: {e}")
    sys.exit(1)

BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "config.yaml"

# Global config
CONFIG = {}
logger = None


def load_config():
    """Load configuration from YAML file."""
    global CONFIG

    if not CONFIG_FILE.exists():
        print(f"Error: Config file not found: {CONFIG_FILE}")
        print("Please ensure config.yaml exists in the script directory")
        sys.exit(1)

    try:
        with open(CONFIG_FILE, 'r') as f:
            CONFIG = yaml.safe_load(f)
        return True
    except yaml.YAMLError as e:
        print(f"Error parsing config file: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Error reading config file: {e}")
        sys.exit(1)


def setup_logging():
    """Set up logging based on config."""
    global logger

    log_level = CONFIG.get('processing', {}).get('log_level', 'INFO').upper()
    log_format = '%(asctime)s - %(levelname)s - %(message)s'

    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format=log_format
    )
    logger = logging.getLogger(__name__)


def get_page_size():
    """Get ReportLab page size object from config."""
    size_name = CONFIG.get('pdf', {}).get('page_size', 'letter').lower()

    page_sizes = {
        'letter': letter,
        'a4': A4,
        'legal': legal
    }

    return page_sizes.get(size_name, letter)


def setup_directories():
    """Ensure directories exist."""
    dirs = CONFIG.get('directories', {})
    input_dir = BASE_DIR / dirs.get('input_dir', 'input_files')
    output_dir = BASE_DIR / dirs.get('output_dir', 'output_files')

    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"Input directory: {input_dir}")
    logger.info(f"Output directory: {output_dir}")

    return input_dir, output_dir


def extract_text_from_html(html_bytes):
    """
    Extract plain text from HTML body.
    Handles emails stored in HTML format with proper encoding and line break handling.
    Preserves list structure (numbered and bulleted lists).
    """
    if not html_bytes:
        return None

    try:
        import re

        # Extract charset from HTML meta tag
        charset = 'windows-1252'  # Default for Outlook HTML emails

        if isinstance(html_bytes, bytes):
            # Check declared charset in HTML
            html_preview = html_bytes[:1000].decode('utf-8', errors='ignore')
            if 'charset=' in html_preview:
                match = re.search(r'charset=([^\s"\'>;]+)', html_preview)
                if match:
                    charset = match.group(1)

            # Decode using correct charset
            html_text = html_bytes.decode(charset, errors='replace')
        else:
            html_text = html_bytes

        # Parse with BeautifulSoup
        soup = BeautifulSoup(html_text, 'html.parser')

        # Import NavigableString early for use in multiple places
        from bs4 import NavigableString
        import re

        # Remove script and style elements
        for script in soup(['script', 'style']):
            script.decompose()

        # Convert tables to readable text format
        for table in soup.find_all('table'):
            table_lines = []
            rows = table.find_all('tr')

            for row in rows:
                cells = row.find_all(['td', 'th'])
                cell_texts = [cell.get_text(separator=' ', strip=True) for cell in cells]

                # Join cells with | separator
                row_text = ' | '.join(cell_texts)
                table_lines.append(row_text)

            # Replace table with formatted text
            table_text = '\n'.join(table_lines) + '\n'
            table.replace_with(NavigableString(table_text))

        # Preserve list structure: convert <ol>/<ul>/<li> to text with numbering/bullets

        for ol in soup.find_all('ol'):
            list_items = ol.find_all('li', recursive=False)
            start = int(ol.get('start', 1))
            for idx, li in enumerate(list_items, start=start):
                # Replace <li> content with numbered text
                li_text = li.get_text(separator=' ', strip=True)
                # Check if text already starts with a number pattern (e.g., "1.", "2.")
                # Strip to handle tabs/whitespace in the HTML
                text_check = li_text.strip()
                if re.match(r'^\d+[.)]\s', text_check):
                    # Already has numbering, use as-is
                    numbered_text = f"{text_check}\n"
                else:
                    # Add numbering
                    numbered_text = f"{idx}. {text_check}\n"
                li.replace_with(NavigableString(numbered_text))
            # Unwrap the ol tag
            ol.unwrap()

        for ul in soup.find_all('ul'):
            list_items = ul.find_all('li', recursive=False)
            for li in list_items:
                # Replace <li> content with bulleted text
                li_text = li.get_text(separator=' ', strip=True)
                # Check if text already starts with a bullet/asterisk pattern
                text_check = li_text.strip()
                if re.match(r'^[*•\-]\s', text_check) or text_check.startswith('*'):
                    # Already has bullet, normalize * to •
                    if text_check.startswith('*'):
                        bulleted_text = f"• {text_check[1:].lstrip()}\n"
                    else:
                        bulleted_text = f"{text_check}\n"
                else:
                    # Add bullet
                    bulleted_text = f"• {text_check}\n"
                li.replace_with(NavigableString(bulleted_text))
            # Unwrap the ul tag
            ul.unwrap()

        # Get text while preserving block-level element boundaries
        # Insert newlines after block-level elements before extracting text
        block_elements = ['div', 'p', 'blockquote', 'hr', 'li', 'tr', 'table']
        for elem_name in block_elements:
            for elem in soup.find_all(elem_name):
                # Add a newline after the element (before it's unwrapped)
                elem.append(NavigableString('\n'))

        # Get text
        text = soup.get_text()

        # Normalize line endings (CRLF and CR to LF)
        text = text.replace('\r\n', '\n').replace('\r', '')

        # Clean up excessive tabs (common in Outlook HTML) - replace multiple tabs with spaces
        text = text.replace('\t\t\t\t', '    ')  # 4 tabs -> 4 spaces (indentation)
        text = text.replace('\t\t\t', '   ')    # 3 tabs -> 3 spaces
        text = text.replace('\t\t', '  ')       # 2 tabs -> 2 spaces
        text = text.replace('\t', ' ')          # single tab -> single space

        # Split into lines and clean up
        lines = text.split('\n')

        # Strip whitespace from each line but preserve structure
        cleaned_lines = [line.rstrip() for line in lines]

        # Remove excessive consecutive blank lines (more than 2 in a row)
        # but preserve single blank lines for readability
        final_lines = []
        blank_count = 0
        for line in cleaned_lines:
            if not line.strip():
                blank_count += 1
                # Only add blank line if we haven't had 2 consecutive blanks
                if blank_count <= 1:
                    final_lines.append(line)
            else:
                blank_count = 0
                final_lines.append(line)

        # Strip leading and trailing blank lines
        while final_lines and not final_lines[0].strip():
            final_lines.pop(0)
        while final_lines and not final_lines[-1].strip():
            final_lines.pop()

        text = '\n'.join(final_lines)

        return text if text else None

    except Exception as e:
        logger.warning(f"Could not extract text from HTML body: {e}")
        return None


def get_email_content(msg_path):
    """
    Extract content from MSG file verbatim.
    Returns a string with the raw email content.
    Removes null bytes that may be embedded in extracted strings.
    Handles both plain text and HTML-format emails.
    """
    try:
        msg = extract_msg.Message(str(msg_path))

        # Build verbatim content
        lines = []

        content_cfg = CONFIG.get('content', {})
        include_empty_cc = content_cfg.get('include_empty_cc', False)

        # Helper function to clean null bytes from strings
        def clean_null_bytes(text):
            """Remove null bytes from text."""
            if text is None:
                return None
            return text.replace('\x00', '')

        # Add email metadata as extracted (verbatim, but cleaned)
        subject = clean_null_bytes(msg.subject)
        if subject:
            lines.append(f"Subject: {subject}")

        sender = clean_null_bytes(msg.sender)
        if sender:
            lines.append(f"From: {sender}")

        to = clean_null_bytes(msg.to)
        if to:
            lines.append(f"To: {to}")

        cc = clean_null_bytes(msg.cc)
        if cc and cc != "None":
            lines.append(f"CC: {cc}")
        elif include_empty_cc and (msg.cc is None or msg.cc == "None"):
            lines.append("CC: ")

        date = clean_null_bytes(str(msg.date)) if msg.date else None
        if date:
            lines.append(f"Date: {date}")

        lines.append("")  # Blank line separator

        # Add body content verbatim if it exists
        # Handle both plain text (msg.body) and HTML (msg.htmlBody) formats
        body = None
        if msg.body:
            # Plain text body
            body = clean_null_bytes(msg.body)
        elif hasattr(msg, 'htmlBody') and msg.htmlBody:
            # HTML-format body - extract text from HTML
            body = extract_text_from_html(msg.htmlBody)

        if body:
            max_lines = content_cfg.get('max_body_lines', 0)
            if max_lines > 0:
                body_lines = body.split('\n')[:max_lines]
                lines.append('\n'.join(body_lines))
            else:
                lines.append(body)

        return "\n".join(lines)

    except Exception as e:
        logger.error(f"Error extracting content from {msg_path}: {e}")
        raise


def create_pdf(content_text, output_path):
    """
    Create a PDF from verbatim email content using ReportLab.
    Uses PDF settings from config.
    """
    try:
        # Get PDF configuration
        pdf_cfg = CONFIG.get('pdf', {})
        margins = pdf_cfg.get('margins', {})
        font_cfg = pdf_cfg.get('font', {})

        top_margin = margins.get('top', 36)
        bottom_margin = margins.get('bottom', 36)
        left_margin = margins.get('left', 36)
        right_margin = margins.get('right', 36)

        font_family = font_cfg.get('family', 'Courier')
        font_size = font_cfg.get('size', 9)
        line_spacing = font_cfg.get('line_spacing', 12)

        # Get page size from config
        page_size = get_page_size()

        doc = SimpleDocTemplate(
            str(output_path),
            pagesize=page_size,
            rightMargin=right_margin,
            leftMargin=left_margin,
            topMargin=top_margin,
            bottomMargin=bottom_margin,
        )

        # Container for PDF elements
        elements = []

        # Get standard styles
        styles = getSampleStyleSheet()

        # Create a monospace style to preserve formatting
        mono_style = ParagraphStyle(
            'Mono',
            parent=styles['Normal'],
            fontSize=font_size,
            fontName=font_family,
            leading=line_spacing,
            leftIndent=0,
            rightIndent=0,
            spaceAfter=0,
            alignment=0,
            wordWrap=None
        )

        # Split content into lines and add to PDF
        lines = content_text.split('\n')
        for line in lines:
            # Escape special characters for ReportLab XML
            line_escaped = (line
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )

            # Use Preformatted to preserve spacing and line breaks
            if line_escaped.strip():  # Non-empty line
                elements.append(Paragraph(line_escaped, mono_style))
            else:  # Empty line
                elements.append(Spacer(1, 0.1 * inch))

        # Build PDF
        doc.build(elements)
        logger.info(f"PDF created successfully: {output_path}")
        return True

    except Exception as e:
        logger.error(f"Error creating PDF for {output_path}: {e}")
        raise


def convert_msg_to_pdf(msg_path, output_dir):
    """
    Convert a single MSG file to PDF, preserving verbatim content.
    """
    try:
        logger.info(f"Processing: {msg_path.name}")

        # Check if we should skip files with empty body
        content_cfg = CONFIG.get('content', {})
        skip_empty = content_cfg.get('skip_empty_body', False)

        # Extract email content verbatim
        content = get_email_content(msg_path)

        if skip_empty and not content.strip():
            logger.warning(f"Skipping (empty): {msg_path.name}")
            return None

        # Generate output filename
        output_name = msg_path.stem + ".pdf"
        output_path = output_dir / output_name

        # Create PDF
        create_pdf(content, output_path)

        logger.info(f"✓ Completed: {output_name}")
        return True

    except Exception as e:
        logger.error(f"✗ Failed to convert {msg_path.name}: {e}")
        stop_on_error = CONFIG.get('processing', {}).get('stop_on_error', False)
        if stop_on_error:
            raise
        return False


def main():
    """Main conversion function."""
    # Load configuration first
    load_config()

    # Set up logging based on config
    setup_logging()

    logger.info("Starting MSG to PDF conversion...")
    logger.info(f"Config file: {CONFIG_FILE}")

    # Setup directories
    input_dir, output_dir = setup_directories()

    # Get file pattern from config
    file_pattern = CONFIG.get('processing', {}).get('file_pattern', '*.msg')

    # Get all MSG files matching pattern
    msg_files = sorted(input_dir.glob(file_pattern))

    if not msg_files:
        logger.warning(f"No files matching pattern '{file_pattern}' found in {input_dir}")
        return

    logger.info(f"Found {len(msg_files)} file(s) to convert")

    # Convert each file
    successful = 0
    failed = 0
    skipped = 0

    for msg_file in msg_files:
        try:
            result = convert_msg_to_pdf(msg_file, output_dir)
            if result is True:
                successful += 1
            elif result is False:
                failed += 1
            else:  # None = skipped
                skipped += 1
        except Exception as e:
            logger.error(f"Unexpected error processing {msg_file.name}: {e}")
            failed += 1

    # Summary
    show_summary = CONFIG.get('output', {}).get('show_summary', True)
    if show_summary:
        logger.info("=" * 50)
        logger.info(f"Conversion Complete!")
        logger.info(f"Successful: {successful}")
        logger.info(f"Failed: {failed}")
        if skipped > 0:
            logger.info(f"Skipped: {skipped}")
        logger.info(f"Total: {len(msg_files)}")
        logger.info("=" * 50)

    return failed == 0


if __name__ == "__main__":
    try:
        success = main()
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\nConversion interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"Fatal error: {e}")
        sys.exit(1)
