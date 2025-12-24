#!/usr/bin/env python3
"""
Convert MSG files to HTML format, preserving verbatim content.
Uses configuration from config.yaml file.
"""

import os
import sys
from pathlib import Path
from datetime import datetime
import logging
from html import escape

try:
    import yaml
    import extract_msg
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


def setup_directories():
    """Ensure directories exist."""
    dirs = CONFIG.get('directories', {})
    input_dir = BASE_DIR / dirs.get('input_dir', 'input_files')
    # Use separate output directory for HTML
    output_dir = BASE_DIR / "output_files_html"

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
    Returns a dictionary with email data.
    Removes null bytes that may be embedded in extracted strings.
    Handles both plain text and HTML-format emails.
    """
    try:
        msg = extract_msg.Message(str(msg_path))

        # Helper function to clean null bytes from strings
        def clean_null_bytes(text):
            """Remove null bytes from text."""
            if text is None:
                return None
            return text.replace('\x00', '')

        content_cfg = CONFIG.get('content', {})
        include_empty_cc = content_cfg.get('include_empty_cc', False)

        # Handle both plain text and HTML body
        body = None
        if msg.body:
            # Plain text body
            body = clean_null_bytes(msg.body)
        elif hasattr(msg, 'htmlBody') and msg.htmlBody:
            # HTML-format body - extract text from HTML
            body = extract_text_from_html(msg.htmlBody)

        # Extract and clean all fields
        content = {
            'subject': clean_null_bytes(msg.subject) or "(No Subject)",
            'sender': clean_null_bytes(msg.sender) or "Unknown",
            'to': clean_null_bytes(msg.to) or "Unknown",
            'cc': clean_null_bytes(msg.cc),
            'date': clean_null_bytes(str(msg.date)) if msg.date else "Unknown",
            'body': body if body else "(No body content)",
        }

        return content

    except Exception as e:
        logger.error(f"Error extracting content from {msg_path}: {e}")
        raise


def create_html(email_content, output_path):
    """
    Create an HTML file from email content.
    """
    try:
        html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{escape(email_content['subject'])}</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background-color: #f5f5f5;
            padding: 20px;
            line-height: 1.6;
            color: #333;
        }}

        .container {{
            max-width: 900px;
            margin: 0 auto;
            background-color: white;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
            overflow: hidden;
        }}

        .email-header {{
            background-color: #f8f9fa;
            padding: 24px;
            border-bottom: 1px solid #e0e0e0;
        }}

        .email-subject {{
            font-size: 24px;
            font-weight: 600;
            color: #1a1a1a;
            margin-bottom: 16px;
            word-break: break-word;
        }}

        .email-metadata {{
            display: grid;
            grid-template-columns: auto 1fr;
            gap: 12px 16px;
            font-size: 14px;
        }}

        .metadata-label {{
            font-weight: 600;
            color: #555;
            min-width: 60px;
        }}

        .metadata-value {{
            color: #333;
            word-break: break-word;
        }}

        .email-body {{
            padding: 24px;
            background-color: #ffffff;
        }}

        .email-body-content {{
            white-space: pre-wrap;
            word-wrap: break-word;
            font-family: 'Courier New', Courier, monospace;
            font-size: 13px;
            line-height: 1.5;
            color: #333;
        }}

        .footer {{
            padding: 12px 24px;
            background-color: #f8f9fa;
            border-top: 1px solid #e0e0e0;
            font-size: 12px;
            color: #999;
            text-align: center;
        }}

        @media (max-width: 600px) {{
            body {{
                padding: 10px;
            }}

            .email-header {{
                padding: 16px;
            }}

            .email-body {{
                padding: 16px;
            }}

            .email-subject {{
                font-size: 18px;
            }}

            .email-metadata {{
                grid-template-columns: 1fr;
                gap: 8px;
            }}
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="email-header">
            <div class="email-subject">{escape(email_content['subject'])}</div>
            <div class="email-metadata">
                <div class="metadata-label">From:</div>
                <div class="metadata-value">{escape(email_content['sender'])}</div>

                <div class="metadata-label">To:</div>
                <div class="metadata-value">{escape(email_content['to'])}</div>
"""

        # Add CC if present
        if email_content['cc'] and email_content['cc'] != "None":
            html_content += f"""                <div class="metadata-label">CC:</div>
                <div class="metadata-value">{escape(email_content['cc'])}</div>
"""

        html_content += f"""                <div class="metadata-label">Date:</div>
                <div class="metadata-value">{escape(email_content['date'])}</div>
            </div>
        </div>

        <div class="email-body">
            <div class="email-body-content">{escape(email_content['body'])}</div>
        </div>

        <div class="footer">
            <p>Generated from MSG file | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
        </div>
    </div>
</body>
</html>"""

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(html_content)

        logger.info(f"HTML created successfully: {output_path}")
        return True

    except Exception as e:
        logger.error(f"Error creating HTML for {output_path}: {e}")
        raise


def convert_msg_to_html(msg_path, output_dir):
    """
    Convert a single MSG file to HTML.
    """
    try:
        logger.info(f"Processing: {msg_path.name}")

        # Extract email content
        content = get_email_content(msg_path)

        # Generate output filename
        output_name = msg_path.stem + ".html"
        output_path = output_dir / output_name

        # Create HTML
        create_html(content, output_path)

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

    logger.info("Starting MSG to HTML conversion...")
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

    for msg_file in msg_files:
        try:
            if convert_msg_to_html(msg_file, output_dir):
                successful += 1
            else:
                failed += 1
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
