# Project Documentation

## Overview
This project is a Python-based application with modular components for agents, services, tools, and utilities. It appears to be designed for knowledge automation, file QA, and integration with external services such as Databricks, Redis, and SharePoint.

---

## Directory Structure

- **agents/**: Contains agent logic for Databricks, file QA, supervisors, and workers.
- **services/**: Service layer for connectors (Databricks, SharePoint), QA, file storage, LLM, memory, and Redis.
- **tools/**: Tools and utilities for agents, Teams bot, and app logic.
- **utils/**: Utility functions for configuration, logging, exception handling, and SharePoint base64 encoding.
- **prompts/**: Prompt templates and scripts for various NLP tasks.
- **outputs/**: Likely used for generated output files.
- **tmp/**: Temporary files and data.
- **doc/**: Documentation files (this folder).

---

## Key Files

- `main.py`: Likely the main entry point for the application.
- `function_app.py` / `function_app_old.py`: Azure Function app entry points.
- `requirements.txt`: Python dependencies.
- `test_azure_openai.py`: Test script for Azure OpenAI integration.

---

## Setup Instructions

1. **Install Dependencies**
   ```powershell
   pip install -r requirements.txt
   ```
2. **Configure Environment**
   - Edit `local.settings.json` and `host.json` for Azure Functions.
   - Update any service credentials in the `utils/config.py` or relevant files.
3. **Run the Application**
   - For Azure Functions:
     ```powershell
     func host start
     ```
   - For standalone scripts:
     ```powershell
     python main.py
     ```

---

## Main Components

### Agents
- **databricks_agent.py**: Handles Databricks-specific agent logic.
- **fileqa_agents.py**: Agents for file-based QA tasks.
- **supervisor.py**: Supervisory logic for managing agents.
- **workers.py**: Worker agent logic.

### Services
- **databricks_connector.py**: Connects to Databricks workspaces.
- **file_loader.py**: Loads files for processing.
- **llm_service.py**: Integrates with large language models (LLMs).
- **memory_service.py**: Manages memory/state for agents.
- **redis_service.py**: Redis-based caching or state management.
- **sharepoint_service.py**: Connects to SharePoint for file operations.

### Tools
- **agent_tools.py**: Utility tools for agents.
- **teams_bot.py**: Microsoft Teams bot integration.
- **app.py**: Application logic for tools.

### Utils
- **config.py**: Configuration management.
- **logger.py**: Logging utilities.
- **exception_handler.py**: Error handling.

### Prompts
- **Various .py files**: Prompt templates for NLP tasks such as topic analysis, article generation, and quality review.

---

## Knowledge Article Creation Process

## Overview
This section details the end-to-end process for automated Knowledge Article (KA) creation from meeting recordings, transcripts, and documents using the project’s modular pipeline. The system leverages Azure OpenAI, Azure Speech, and SharePoint integration to automate the extraction, analysis, and generation of business knowledge articles.

---

## Pipeline Steps

### 1. Input Collection
- **Supported Inputs:**
  - Audio/video files (`.mp4`, `.wav`) from meetings or calls
  - Document files (`.docx`, `.txt`, `.pdf`) containing meeting notes or transcripts
  - Files are typically uploaded to a SharePoint folder structure (e.g., `input_files`, `Recordings`, `Transcripts`)

### 2. Transcription (if needed)
- **Service:** Azure Speech-to-Text
- **Logic:**
  - Audio/video files in the `Recordings` folder are transcribed to text.
  - Transcripts are saved as `.docx` or `.txt` files in the `Transcripts` folder.
  - See: `generate_transcripts_from_recordings` in `services/ka.py`

### 3. Transcript Aggregation
- **Logic:**
  - All transcript files in the `Transcripts` folder are loaded and combined into a single text corpus.
  - Handles `.docx`, `.txt`, and (optionally) `.pdf` files.
  - See: `generate_knowledge_article_from_transcripts` in `services/ka.py`, `services/ka_folder_enhancement.py`, `services/ka_singleka.py`.

### 4. Knowledge Article Generation
- **LLM Service:** Azure OpenAI
- **Prompt Engineering:**
  - Prompts in `prompts/ka_prompts.py` and `prompts/system_prompts.py` guide the LLM to:
    - Generate an abstract/introduction
    - Identify key topics and intent
    - Write detailed sections for each topic
    - Compose a conclusion
  - See: `generate_knowledge_article` in `services/ka.py`, `services/ka_folder_enhancement.py`, `services/ka_singleka.py`.

- **Output Structure:**
  - Abstract
  - Chapters/Sections (one per topic)
  - Conclusion
  - Output is formatted as a `.docx` file using `create_formatted_docx_bytes` and uploaded to SharePoint.

### 5. Quality Review (Optional)
- **Logic:**
  - A quality review report can be generated using a dedicated prompt and LLM call.
  - See: `tools/agent_tools.py` for quality review logic.

### 6. Orchestration & Automation
- **Azure Functions:**
  - Orchestrators and activities in `function_app.py` automate the pipeline:
    - `ka_initialize_activity`: Prepares context and input
    - `ka_transcribe_activity`: Handles transcription
    - `ka_create_article_activity`: Generates the knowledge article
    - `knowledge_article_orchestrator`: Coordinates the full workflow

- **Agents:**
  - Worker agents in `agents/workers.py` and tools in `tools/agent_tools.py` encapsulate the KA generation logic for use in multi-agent or chatbot scenarios.

---

## SharePoint Integration
- **Authentication:** Uses Microsoft Graph API with credentials from environment variables.
- **Folder Structure:**
  - `input_files/` – Raw meeting files
  - `Recordings/` – Audio/video files
  - `Transcripts/` – Generated or uploaded transcripts
  - `Knowledge_Articles/` – Final KA `.docx` files
- **File Operations:**
  - Upload/download handled by utility functions in `services/ka.py`, `services/ka_folder_enhancement.py`, `services/ka_singleka.py`.

---

## Key Functions & Files
- `services/ka.py`, `services/ka_folder_enhancement.py`, `services/ka_singleka.py`: Core KA pipeline logic
- `prompts/ka_prompts.py`, `prompts/system_prompts.py`: LLM prompt templates
- `tools/agent_tools.py`: Tool wrappers for agent and chatbot use
- `function_app.py`: Azure Functions orchestration
- `agents/workers.py`: Agent definitions for KA generation

---

## Detailed Module Descriptions

### `services/ka.py`
This is the core service module for knowledge article generation. It orchestrates the entire pipeline:
- **Transcription:** Uses Azure Speech to transcribe audio/video files.
- **Transcript Aggregation:** Loads and combines all transcript files from SharePoint.
- **Knowledge Article Generation:** Calls the LLM with custom prompts to generate the article structure (abstract, topics, conclusion).
- **Formatting & Upload:** Formats the article as a `.docx` and uploads it to SharePoint.
- **Key Functions:**
  - `generate_transcripts_from_recordings`: Handles audio/video transcription.
  - `generate_knowledge_article_from_transcripts`: Aggregates transcripts and generates the article.
  - `generate_knowledge_article`: Applies prompt logic to produce the final article.
  - `generate_knowledge_article_for_sharepoint_folder`: End-to-end pipeline for a SharePoint folder.

### `prompts/ka_prompts.py`
This file contains prompt templates for the LLM, guiding the structure and style of generated knowledge articles:
- **Topic Identification:** Prompts to extract distinct topics from transcripts.
- **Section Writing:** Prompts for writing detailed sections for each topic.
- **Abstract/Conclusion:** Prompts for generating the article’s abstract and conclusion.
- **Customization:** Prompts are business-specific (e.g., Delek company context) and can be edited for tone, structure, or compliance needs.

### `prompts/system_prompts.py`
Contains system-level instructions and meta-prompts for the LLM:
- **Pipeline Guidance:** Describes the full KA generation workflow for the LLM, ensuring it follows the correct sequence (abstract, topics, conclusion, quality review).
- **Critical Instructions:** Enforces strict adherence to folder paths and output formats.
- **Quality Review:** Includes prompts for reviewing and improving the generated article’s clarity, structure, and completeness.

---

## Example Workflow
1. User uploads meeting files to a SharePoint folder.
2. The orchestrator triggers transcription (if needed).
3. All transcripts are aggregated.
4. The LLM generates a structured knowledge article.
5. The article is formatted and uploaded to SharePoint.
6. (Optional) A quality review report is generated.

---

## Extending & Customizing
- **Prompts:** Edit `prompts/ka_prompts.py` to change article style, structure, or tone.
- **File Types:** Add support for new file types in the transcript aggregation step.
- **Output:** Customize formatting in `create_formatted_docx_bytes`.
- **Automation:** Integrate with other systems via Azure Functions or agent tools.

---

## Testing
- Use `test_azure_openai.py` for testing Azure OpenAI integration.
- Add more tests as needed in a `tests/` directory (recommended for future development).

---

## Contributing
1. Fork the repository.
2. Create a new branch for your feature or bugfix.
3. Commit your changes with clear messages.
4. Submit a pull request for review.

---

## License
Specify your project license here (e.g., MIT, Apache 2.0).

---

## Contact
Add contact information or links to documentation/support resources here.

---

*Last updated: September 5, 2025*
