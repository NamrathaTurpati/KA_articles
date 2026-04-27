"""
Knowledge Article generation (local files only — no SharePoint).
- Extracts text from docx, txt, pdf, subtitles; transcribes audio/video via Azure Speech.
- Builds a structured article with Azure OpenAI (LangChain) and returns formatted .docx bytes.
"""
import requests
import json
import os
import re
#from openai import AzureOpenAI
from docx import Document
from pathlib import Path
from string import Template
from dotenv import load_dotenv
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from utils.logger import logger
from datetime import datetime
from io import BytesIO
import shutil
import subprocess
import tempfile

from string import Template
from langchain_core.messages import HumanMessage, SystemMessage

from prompts.ka_prompts import (
    abstract_intro,
    intent,
    identify_topics,
    analyze_topic,
    conclusion,
    # refine_topics,
    # quality_review
)
from .llm_service import get_langchain_client
from io import BytesIO
from docx import Document
from docx.shared import Pt
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH


import os
import io
import requests
from urllib.parse import unquote, urlparse, urlunparse, quote
from dotenv import load_dotenv

# File type definitions
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.avi', '.mkv', '.wmv', '.flv', '.webm'}
AUDIO_EXTENSIONS = {'.wav', '.mp3', '.m4a', '.aac', '.ogg'}
DOC_EXTENSIONS = {'.docx', '.doc', '.txt', '.pdf','.vtt','.srt'}
RECORDING_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS
TRANSCRIPT_EXTENSIONS = DOC_EXTENSIONS
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS | DOC_EXTENSIONS

load_dotenv()

AZURE_SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION")
AZURE_SPEECH_KEY = os.getenv("AZURE_SPEECH_KEY")


def _ffmpeg_executable() -> str:
    """
    Resolve the real ffmpeg binary. Note: `pip install ffmpeg-python` does not install ffmpeg;
    it only wraps subprocess calls. Prefer system ffmpeg, else bundled binary from imageio-ffmpeg.
    """
    path = (os.environ.get("FFMPEG_PATH") or os.environ.get("ffmpeg_path") or "").strip()
    if path and os.path.isfile(path):
        return path
    which = shutil.which("ffmpeg")
    if which:
        return which
    try:
        import imageio_ffmpeg

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and os.path.isfile(bundled):
            return bundled
    except Exception:
        pass
    return ""


def _media_has_audio_stream(media_path: str):
    """
    True if ffmpeg reports an audio stream in the file, False if only video/other and no audio,
    None if probe could not run (non-fatal; conversion is still attempted).
    """
    ffmpeg = _ffmpeg_executable()
    if not ffmpeg:
        return None
    try:
        r = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", media_path],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    err = (r.stderr or "") + (r.stdout or "")
    if re.search(r"Stream\s+#\d+:\d+[^:]*:\s*Audio", err, re.IGNORECASE):
        return True
    if re.search(r"Stream\s+#\d+:\d+[^:]*:\s*Video", err, re.IGNORECASE) and not re.search(
        r"Stream\s+#\d+:\d+[^:]*:\s*Audio", err, re.IGNORECASE
    ):
        return False
    return None


def _extract_wav_for_azure_speech(media_path: str) -> str:
    """
    Azure Speech `transcriptions:transcribe` rejects many video containers (e.g. MP4)
    with InvalidAudioFormat. Convert to 16 kHz mono PCM WAV. Caller must delete the file.
    """
    ffmpeg = _ffmpeg_executable()
    if not ffmpeg:
        raise RuntimeError(
            "Video files need the ffmpeg program: install system ffmpeg and add it to PATH, "
            "set FFMPEG_PATH to ffmpeg.exe, or run `pip install imageio-ffmpeg` (bundled binary). "
            "`ffmpeg-python` alone does not install ffmpeg. Alternatively upload WAV or MP3."
        )
    fd, out_path = tempfile.mkstemp(prefix="ka_speech_", suffix=".wav")
    os.close(fd)

    has_audio = _media_has_audio_stream(media_path)
    if has_audio is False:
        try:
            os.remove(out_path)
        except OSError:
            pass
        raise RuntimeError(
            "This file has no audio stream (common for some meeting exports that are video-only). "
            "Azure Speech needs audio—use a file with a recorded track, or upload WAV/MP3."
        )

    # Map first audio stream explicitly; -f wav avoids muxer edge cases on Windows.
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        media_path,
        "-map",
        "0:a:0",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        "-f",
        "wav",
        out_path,
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=7200)
    except FileNotFoundError as e:
        try:
            os.remove(out_path)
        except OSError:
            pass
        raise RuntimeError("ffmpeg executable not found.") from e
    except subprocess.CalledProcessError as e:
        try:
            os.remove(out_path)
        except OSError:
            pass
        err = (e.stderr or e.stdout or str(e)).strip()
        hint = ""
        low = err.lower()
        if "does not contain any stream" in low or "invalid argument" in low:
            hint = (
                " Often the container has no audio track (e.g. slides-only or silent export); "
                "use a recording with sound or WAV/MP3."
            )
        raise RuntimeError(f"ffmpeg could not extract audio: {err[:800]}{hint}") from e
    except subprocess.TimeoutExpired as e:
        try:
            os.remove(out_path)
        except OSError:
            pass
        raise RuntimeError("ffmpeg timed out while extracting audio.") from e
    if not os.path.isfile(out_path) or os.path.getsize(out_path) < 1:
        try:
            os.remove(out_path)
        except OSError:
            pass
        raise RuntimeError("ffmpeg produced an empty WAV file.")
    return out_path


def transcribe_audio(audio_file_path):
    """Transcribe audio file using Azure Speech to Text API."""
    url = f"https://{AZURE_SPEECH_REGION}.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe?api-version=2024-11-15"
 
    headers = {
        "Accept": "application/json",
        "Ocp-Apim-Subscription-Key": AZURE_SPEECH_KEY
    }
 
    payload = {
        'definition': '''
        {
            "locales":["en-US"],
            "profanityFilterMode": "Masked",
            "channels": [0]
        }
        '''
    }
 
    files = [
        ('audio', (os.path.basename(audio_file_path), open(audio_file_path, 'rb'), 'audio/wav'))
    ]
 
    response = requests.post(url, headers=headers, data=payload, files=files)
    if response.status_code != 200:
        raise Exception(f"Azure Speech API Error: {response.text}")
    return response.json()

def load_docx_text(file_path):
    """Load and extract clean text from a .docx file."""
    doc = Document(file_path)
    return "\n".join([para.text.strip() for para in doc.paragraphs if para.text.strip()])

def combine_transcripts_from_folder(folder_path="."):
    """Combine transcripts from .docx and audio files in a folder into one text string."""
    files = os.listdir(folder_path)
    files.sort()

    if not any(f.lower().endswith(('.docx', '.wav','.mp4')) for f in files):
        raise FileNotFoundError("No .docx or .wav or .mp4 files found in the folder.")

    combined_text = ""
    meeting_counter = 1

    for filename in files:
        file_path = os.path.join(folder_path, filename)
        try:
            if filename.lower().endswith(".docx"):
                logger.info(f"📄 Processing DOCX: {filename}")
                content = load_docx_text(file_path)
            elif os.path.splitext(filename)[1].lower() in RECORDING_EXTENSIONS:
                logger.info(f"🔊 Transcribing: {filename}")
                content = extract_text_from_local_file(file_path)
            else:
                continue

            combined_text += f"\n\n=== Meeting {meeting_counter}: {filename} ===\n\n{content}"
            meeting_counter += 1
        
        except Exception as e:
            logger.error(f"⚠️ Skipping file {filename} due to error: {e}")
    return combined_text.strip()



def call_azure_openai(prompt: str) -> str:
    """Call Azure OpenAI via LangChain ChatOpenAI (see services.llm_service.get_langchain_client)."""
    llm = get_langchain_client()
    logger.info("Calling Azure OpenAI via LangChain client")
    try:
        response = llm.invoke(
            [
                SystemMessage(content="You are a helpful assistant."),
                HumanMessage(content=prompt),
            ],
            max_tokens=2048,
            temperature=0.0,
            top_p=0.95,
            frequency_penalty=0,
            presence_penalty=0,
        )
    except Exception as e:
        logger.error("Error calling Azure OpenAI: %s", e)
        raise
    text = getattr(response, "content", None)
    return text if isinstance(text, str) else str(response)

def prompt_abstract_intro(transcript):
    """Create abstract introduction prompt."""
    template = Template(abstract_intro)
    return template.substitute(transcript = transcript)

def prompt_intent(abstract):
    """Create intent prompt."""
    template = Template(intent)
    return template.substitute(abstract = abstract)

def prompt_identify_topics(intent, transcript):
    """Create identify topics prompt."""
    template = Template(identify_topics)
    return template.substitute(intent = intent, transcript=transcript)

def prompt_analyze_topic(topic, transcript):
    """Create analyze topic prompt."""
    template = Template(analyze_topic)
    return template.substitute(topic=topic, transcript=transcript)

def prompt_conclusion(transcript):
    """Create conclusion prompt."""
    template = Template(conclusion)
    return template.substitute(transcript = transcript)


def create_formatted_docx_bytes(content: str, title: str = None) -> bytes:
    """
    Create a .docx file in memory with custom styles and return its bytes.
    Args:
        content (str): The main text content to include in the document.
        title (str, optional): An optional title for the document.
    Returns:
        bytes: The binary content of the .docx file."""
    doc = Document()
    styles = doc.styles

    # Define Title style (optional top title)
    if "CustomTitle" not in styles:
        title_style = styles.add_style("CustomTitle", WD_STYLE_TYPE.PARAGRAPH)
        title_font = title_style.font
        title_font.name = "Calibri"
        title_font.size = Pt(20)
        title_font.bold = True
        title_style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title_style.paragraph_format.space_after = Pt(20)

    # Define Heading style
    if "CustomHeading" not in styles:
        heading_style = styles.add_style("CustomHeading", WD_STYLE_TYPE.PARAGRAPH)
        heading_font = heading_style.font
        heading_font.name = "Calibri"
        heading_font.size = Pt(14)
        heading_font.bold = True
        heading_style.paragraph_format.space_before = Pt(12)
        heading_style.paragraph_format.space_after = Pt(6)

    # Define Body text style
    if "CustomBody" not in styles:
        body_style = styles.add_style("CustomBody", WD_STYLE_TYPE.PARAGRAPH)
        body_font = body_style.font
        body_font.name = "Calibri"
        body_font.size = Pt(11)
        body_font.bold = False
        body_style.paragraph_format.space_after = Pt(8)
        body_style.paragraph_format.line_spacing = 1.5

    # Add title (if provided)
    if title:
        doc.add_paragraph(title, style="CustomTitle")

    # Split content into paragraphs and classify
    paragraphs = content.split("\n\n")
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        is_heading = (
            para.endswith(":") or
            para.startswith(tuple(f"{i}." for i in range(1, 10))) or
            len(para) < 80
        )

        if is_heading:
            doc.add_paragraph(para, style="CustomHeading")
        else:
            doc.add_paragraph(para, style="CustomBody")

    # Save to bytes buffer
    buffer = BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer.read()

import requests

def get_mime_for_extension(ext: str) -> str:
    ext = ext.lower()
    if ext == '.wav':
        return 'audio/wav'
    if ext in {'.mp3'}:
        return 'audio/mpeg'
    if ext in {'.m4a', '.aac'}:
        return 'audio/mp4'
    if ext in VIDEO_EXTENSIONS:
        # For video files, use video/mp4 for MP4 files specifically
        if ext == '.mp4':
            return 'video/mp4'
        # For other video formats, try audio/mp4 as fallback
        return 'audio/mp4'
    if ext in DOC_EXTENSIONS:
        return 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    return 'application/octet-stream'

# ---------------------------
# Azure STT helper (uses streaming upload)
# ---------------------------
def transcribe_audio_from_stream(file_stream, file_name, azure_speech_key, azure_speech_region, content_type=None, timeout_seconds=300):
    """
    Stream-upload a media file to Azure Speech's /transcriptions:transcribe endpoint.
    Note: API response schema may vary; adapt extraction logic below to your service response.
    """
    url = f"https://{azure_speech_region}.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe?api-version=2024-11-15"
    headers = {
        "Accept": "application/json",
        "Ocp-Apim-Subscription-Key": azure_speech_key
    }
    
    # Define the transcription configuration
    definition = {
        "locales": ["en-US"],
        "profanityFilterMode": "Masked",
        "channels": [0]
    }
    
    mime = content_type or 'application/octet-stream'
    
    # Prepare the multipart form data with definition
    files = [
        ('definition', (None, json.dumps(definition), 'application/json')),
        ('audio', (file_name, file_stream, mime))
    ]
    
    logger.info(f"Submitting {file_name} to Azure Speech API with MIME type: {mime}")
    
    try:
        r = requests.post(url, headers=headers, files=files, timeout=timeout_seconds)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.RequestException as e:
        logger.error(f"Azure Speech API request failed for {file_name}: {e}")
        if hasattr(e, 'response') and e.response is not None:
            logger.error(f"Response status: {e.response.status_code}")
            logger.error(f"Response text: {e.response.text}")
        raise

def extract_text_from_azure_response(resp_json):
    """
    Try to extract a textual transcript from Azure response.
    Adjust this function if your Azure response schema is different.
    """
    if not resp_json:
        return ''
    # common schema in your example: combinedPhrases -> [ { "text": ... } ]
    try:
        cp = resp_json.get('combinedPhrases')
        if cp and isinstance(cp, list) and len(cp) > 0:
            return cp[0].get('text', '')
    except Exception:
        pass
    # fallback: some APIs return "recognized" / "results"
    try:
        results = resp_json.get('results')
        if results and isinstance(results, list):
            texts = []
            for r in results:
                if isinstance(r, dict):
                    # each result may contain 'text' or 'display'
                    texts.append(r.get('text') or r.get('display') or '')
            return "\n".join([t for t in texts if t])
    except Exception:
        pass
    # very last fallback: dump JSON as string (shortened)
    return str(resp_json)


def extract_text_from_local_file(file_path: str) -> str:
    """
    Load plain text from a local path (uploaded temp file). No SharePoint.
    Supports docx, txt, pdf, vtt/srt; audio/video via Azure Speech when configured.
    """
    if not file_path or not os.path.isfile(file_path):
        raise FileNotFoundError(f"Not a file: {file_path}")

    ext = os.path.splitext(file_path)[1].lower()

    if ext == ".docx":
        return load_docx_text(file_path)

    if ext in (".txt", ".vtt", ".srt", ".csv", ".md"):
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    if ext == ".pdf":
        try:
            import fitz  # pymupdf
        except ImportError as e:
            raise RuntimeError("PDF extraction requires pymupdf (fitz).") from e
        doc = fitz.open(file_path)
        try:
            return "\n".join(page.get_text() for page in doc)
        finally:
            doc.close()

    if ext in RECORDING_EXTENSIONS:
        if not AZURE_SPEECH_KEY or not AZURE_SPEECH_REGION:
            raise ValueError("AZURE_SPEECH_KEY and AZURE_SPEECH_REGION are required for audio/video.")
        temp_wav = None
        try:
            if ext in VIDEO_EXTENSIONS:
                logger.info("Extracting audio from video for Azure Speech: %s", file_path)
                temp_wav = _extract_wav_for_azure_speech(file_path)
                send_path = temp_wav
                mime = "audio/wav"
                upload_name = os.path.splitext(os.path.basename(file_path))[0] + ".wav"
            else:
                send_path = file_path
                mime = get_mime_for_extension(ext)
                upload_name = os.path.basename(file_path)
            with open(send_path, "rb") as f:
                resp = transcribe_audio_from_stream(
                    f,
                    upload_name,
                    AZURE_SPEECH_KEY,
                    AZURE_SPEECH_REGION,
                    content_type=mime,
                )
            text = extract_text_from_azure_response(resp)
            if not text.strip():
                raise RuntimeError("Speech API returned empty transcript.")
            return text
        finally:
            if temp_wav and os.path.isfile(temp_wav):
                try:
                    os.remove(temp_wav)
                except OSError:
                    pass

    raise ValueError(f"Unsupported file type for extraction: {ext}")


def build_combined_transcript(extractions: list) -> str:
    """Combine per-file extracted text for the LLM (extractions: list of dict with filename, extracted_text)."""
    parts = []
    for i, item in enumerate(extractions, start=1):
        name = item.get("filename") or f"file_{i}"
        text = (item.get("extracted_text") or "").strip()
        if not text:
            continue
        parts.append(f"\n\n=== Source {i}: {name} ===\n\n{text}")
    return "\n".join(parts).strip()


def load_extractions_from_file_results(file_results: list) -> list:
    """Read `extracted_path` from activity outputs (keeps durable payloads small)."""
    out = []
    for r in file_results:
        if not r.get("success"):
            continue
        path = r.get("extracted_path")
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        if text.strip():
            out.append({"filename": r.get("filename"), "extracted_text": text})
    return out


def write_output_docx(session_root: str, article_title: str, docx_bytes: bytes) -> str:
    """Write Knowledge Article .docx under the session directory; returns absolute path."""
    safe = re.sub(r"[^\w\- ]+", "", article_title).strip()[:80] or "Knowledge_Article"
    safe = safe.replace(" ", "_")
    out_dir = os.path.join(session_root, "output")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"Knowledge_Article_{safe}.docx")
    with open(path, "wb") as f:
        f.write(docx_bytes)
    return path


def generate_knowledge_article_docx(article_title: str, combined_transcript: str) -> tuple[str, bytes]:
    """Run LLM pipeline and build formatted docx. Returns (article_markdown_text, docx_bytes)."""
    body = generate_knowledge_article(combined_transcript)
    docx_bytes = create_formatted_docx_bytes(body, title=article_title)
    return body, docx_bytes


def generate_knowledge_article(transcript):
    abstract_intro = ""
    identify_topics = ["Main content"]

    logger.info("🧹 Identifying topic list...")
    try:
        logger.info("📝 Generating abstract and introduction...")
        abstract_intro = call_azure_openai(prompt_abstract_intro(transcript))

        Intent_topics = call_azure_openai(prompt_intent(abstract_intro))

        topic_identify_prompt = prompt_identify_topics(Intent_topics, transcript)
        cleaned_topics_response = call_azure_openai(topic_identify_prompt)

        identify_topics = [
            line.strip("-• ").strip()
            for line in cleaned_topics_response.splitlines()
            if line.strip()
        ]
        if not identify_topics:
            identify_topics = ["Main content"]

    except Exception as e:
        logger.error(f"⚠️ Error refining topics: {e}")
        identify_topics = ["Main content"]
        if not abstract_intro and transcript:
            abstract_intro = (transcript[:4000] + "…") if len(transcript) > 4000 else transcript

    logger.info(f"✅ Final identify topics: {identify_topics}")
    logger.info(f"✅ length of Final identify topics: {len(identify_topics)}")
    logger.info("🧠 Analyzing topics across full transcript...")
    chapters = []

    for idx, topic in enumerate(identify_topics, start=1):
        # logger.info(f"   → Analyzing topic: {topic}")
        topic_summary_parts = []
        try:
            final_topic_summary = call_azure_openai(prompt_analyze_topic(topic, transcript))
        except Exception as e:
            logger.error(f"⚠️ Error generating final topic summary: {e}")
            final_topic_summary = transcript

        chapters.append(final_topic_summary)

    logger.info("🧾 Writing conclusion...")
    conclusion_heading = "Conclusion\n"
    conclusion = call_azure_openai(prompt_conclusion(transcript))
    conclusion = re.sub(r"\*\*\s*.*?\s*\*\*", "", conclusion)
    conclusion_full = f"{conclusion_heading}\n\n{conclusion}"

    abstract_heading = "Abstract\n"
    abstract_full = f"{abstract_heading}\n\n{abstract_intro}"

    chapters_heading = "### chapters\n---"
    chapters_md = "\n\n".join(chapters)  # clean separation between topics
    chapters_full = f"{chapters_md}"

    # chapters_full = f"{chapters_heading}\n\n{chapters}"

    logger.info("✅ Knowledge article generation complete.")
    article_overall = "\n\n".join([abstract_full] + [chapters_full] + [conclusion_full])
    article_overall = re.sub(r"\*\*\s*.*?\s*\*\*", "", article_overall)
    return article_overall
