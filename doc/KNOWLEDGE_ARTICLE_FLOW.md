---

## In-Depth Execution Flow: Function-by-Function

### 1. `_generate_knowledge_article_from_folder` (tools/agent_tools.py)
- **Purpose:** Entry point for the knowledge article pipeline.
- **What Happens:**
  - Receives a SharePoint folder path containing meeting files or transcripts.
  - Calls `transcribe_and_combine_sharepoint_folder(folder_path)` to process the folder.
  - Handles errors and returns a result object with the SharePoint path to the generated article.

### 2. `transcribe_and_combine_sharepoint_folder` (services/ka.py or services/ka_folder_enhancement.py)
- **Purpose:** Orchestrates transcription and aggregation of meeting content.
- **What Happens:**
  - **Transcription:**
    - Calls `generate_transcripts_from_recordings` to transcribe any audio/video files in the folder (using Azure Speech).
    - Saves transcripts as `.docx` or `.txt` in the `Transcripts` subfolder.
  - **Aggregation:**
    - Calls `generate_knowledge_article_from_transcripts` to combine all transcript files into a single text corpus.
    - This function also triggers the next step: knowledge article generation.

### 3. `generate_transcripts_from_recordings` (services/ka.py)
- **Purpose:** Converts audio/video files to text.
- **What Happens:**
  - Iterates over all audio/video files in the `Recordings` subfolder.
  - Uses Azure Speech-to-Text to transcribe each file.
  - Saves each transcript as a `.docx` or `.txt` file in the `Transcripts` subfolder.

### 4. `generate_knowledge_article_from_transcripts` (services/ka.py)
- **Purpose:** Aggregates transcripts and generates the knowledge article.
- **What Happens:**
  - Loads all transcript files from the `Transcripts` subfolder.
  - Combines them into a single text corpus.
  - Calls `generate_knowledge_article(combined_transcript)` to create the article content.
  - Formats the article as a `.docx` file using `create_formatted_docx_bytes`.
  - Uploads the article to the `Knowledge_Articles` subfolder in SharePoint.
  - Returns the SharePoint path to the generated article.

### 5. `generate_knowledge_article` (services/ka.py, ka_folder_enhancement.py, or ka_singleka.py)
- **Purpose:** Uses LLM to generate the article content.
- **What Happens:**
  - Calls prompt templates from `prompts/ka_prompts.py` and `prompts/system_prompts.py` to:
    - Generate an abstract/introduction.
    - Identify key topics and intent.
    - Write detailed sections for each topic.
    - Compose a conclusion.
  - Assembles the full article as a structured text output.

#### Where Are Prompts Used?
- The function `generate_knowledge_article` imports and uses prompt templates from:
  - `prompts/ka_prompts.py`
  - `prompts/system_prompts.py`
- These prompts guide the LLM to structure the article. Example usage:
  ```python
  from prompts.ka_prompts import abstract_intro, intent, identify_topics, analyze_topic, conclusion
  # ...
  abstract_intro = call_azure_openai(prompt_abstract_intro(transcript))
  # ...
  final_topic_summary = call_azure_openai(prompt_analyze_topic(topic, transcript))
  ```
- `prompts/system_prompts.py` provides meta-instructions and pipeline guidance to ensure the LLM follows the correct workflow and output format.
- These prompt files are only used during the LLM-based article generation step, not during transcription or file handling.

- **Note:** There is no prompts.py file in your project. All prompt logic is handled by the two files above.

### 6. `create_formatted_docx_bytes` & Upload (services/ka.py)
- **Purpose:** Formats and stores the article.
- **What Happens:**
  - Converts the article text into a formatted `.docx` file.
  - Uploads the file to the correct SharePoint folder using SharePoint API helpers.

---

## End-to-End Function Call Chain with Internal Details

When the orchestrator triggers `ka_create_article_activity`, the following detailed flow occurs:

1. **ka_create_article_activity (function_app.py)**
   - Receives the payload (question, session_id, files).
   - Calls `chat_with_multi_agent` (main.py) using asyncio.
   - Saves conversation history and returns the result.

2. **chat_with_multi_agent (main.py)**
   - Ensures a session_id exists and loads chat history.
   - Appends the user's question and file paths to the chat history.
   - Prepares the initial state.
   - Calls `_generate_knowledge_article_from_folder` (tools/agent_tools.py) with the folder path(s).
   - Parses and returns the result.

3. **_generate_knowledge_article_from_folder (tools/agent_tools.py)**
   - Receives the SharePoint folder path(s).
   - Calls `transcribe_and_combine_sharepoint_folder` (services/ka.py or services/ka_folder_enhancement.py).
   - Handles errors and returns the SharePoint path to the generated article.

4. **transcribe_and_combine_sharepoint_folder (services/ka.py or services/ka_folder_enhancement.py)**
   - Calls `generate_transcripts_from_recordings` to transcribe audio/video files (if present) using Azure Speech.
   - Saves transcripts as `.docx` or `.txt` in the `Transcripts` subfolder.
   - Calls `generate_knowledge_article_from_transcripts` to aggregate all transcripts and generate the knowledge article.

5. **generate_transcripts_from_recordings (services/ka.py)**
   - Iterates over all audio/video files in the `Recordings` subfolder.
   - Uses Azure Speech-to-Text to transcribe each file.
   - Saves each transcript as a `.docx` or `.txt` file in the `Transcripts` subfolder.

6. **generate_knowledge_article_from_transcripts (services/ka.py)**
   - Loads all transcript files from the `Transcripts` subfolder.
   - Combines them into a single text corpus.
   - Calls `generate_knowledge_article(combined_transcript)` to create the article content.
   - Formats the article as a `.docx` file using `create_formatted_docx_bytes`.
   - Uploads the article to the `Knowledge_Articles` subfolder in SharePoint.
   - Returns the SharePoint path to the generated article.

7. **generate_knowledge_article (services/ka.py, ka_folder_enhancement.py, or ka_singleka.py)**
   - Uses LLM and prompt templates from `prompts/ka_prompts.py` and `prompts/system_prompts.py` to:
     - Generate an abstract/introduction.
     - Identify key topics and intent.
     - Write detailed sections for each topic.
     - Compose a conclusion.
   - Assembles the full article as a structured text output.

8. **create_formatted_docx_bytes & Upload (services/ka.py)**
   - Converts the article text into a formatted `.docx` file.
   - Uploads the file to the correct SharePoint folder using SharePoint API helpers.

---

## Where Are Prompts Used in the Flow?

Prompt templates are a critical part of the knowledge article generation process. In this project, all prompt logic is handled by the following files:
- `prompts/ka_prompts.py`
- `prompts/system_prompts.py`

### Usage in the Pipeline

- The function `generate_knowledge_article` (in `services/ka.py`, `ka_folder_enhancement.py`, or `ka_singleka.py`) imports and uses these prompt templates.
- These prompts guide the LLM to:
  - Generate an abstract/introduction
  - Identify key topics and intent
  - Write detailed sections for each topic
  - Compose a conclusion
- The prompts are referenced directly in the code, for example:
  ```python
  from prompts.ka_prompts import abstract_intro, intent, identify_topics, analyze_topic, conclusion
  # ...
  abstract_intro = call_azure_openai(prompt_abstract_intro(transcript))
  # ...
  final_topic_summary = call_azure_openai(prompt_analyze_topic(topic, transcript))
  ```
- `prompts/system_prompts.py` provides meta-instructions and pipeline guidance to ensure the LLM follows the correct workflow and output format.

### Note
- There is no prompts.py file in your project. All prompt logic is handled by the two files above.
- These prompt files are only used during the LLM-based article generation step, not during transcription or file handling.

---

**This section provides a step-by-step breakdown of the function call chain and what happens inside each function, from the initial trigger to the final storage of the knowledge article in SharePoint.**

---

**Summary:**
- Each function in the pipeline is responsible for a specific step: folder processing, transcription, aggregation, LLM generation, formatting, and upload.
- The flow is strictly sequential, with each function calling the next, ensuring a robust and modular pipeline for knowledge article creation and storage.

---
