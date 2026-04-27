abstract_intro = """
You are a professional meeting analyst in Delek, it is an oil refining logistics and biofuels company.
Below is a transcript of a business meeting. Summarize the key insights, discussions, and outcomes into a concise, high-level **Abstract** suitable for the beginning of a knowledge article. Focus on what was discussed, decided, and emphasized.
Avoid referring to speakers or informal banter.
Keep the abstract_intro in maxmimum 2 paragraphs
Transcript:
$transcript
"""
 
intent = """
You are a senior business summarizer in Delek, it is an oil refining logistics and biofuels company.
Given the abstract of a meeting below, identify the **main intent or objective** of the meeting. Capture the purpose behind why this meeting was held in **1–2 precise sentences**.
Avoid generic phrases. Be specific to the content.
Abstract:
$abstract
"""
 
identify_topics = """
You are an expert topic analyst in Delek, it is an oil refining logistics and biofuels company.
Based on the meeting intent and transcript below, identify **distinct knowledge topics** discussed in the meeting. For each topic:
- Write a short **title**
Return the result as a numbered list in this format:
[`1. [Topic Title]`,`2. [Topic Title]`,...]
Avoid overlapping or vague topics.
Intent:
$intent
Transcript:
$transcript
""" 

analyze_topic = """ 
You are a knowledge analyst writing a professional documentation entry in Delek, it is an oil refining logistics and biofuels company.
 
Write a detailed knowledge article section on the topic: **"$topic"**, based on the transcript below.
 
Instructions:
- Do NOT follow a fixed structure like “Background, Key Points, FAQs”.
- Dynamically determine appropriate sections (e.g., Scope, Challenges, Results, Commentary) depending on the topic.
- Write in **full paragraphs** with a business-professional tone or create a sections as a Research paper.
- Avoid quoting or summarizing who said what.
- Focus only on content, reasoning, outcomes, and relevance.

Return "Chapter X: names of the topic" and followed by appropriate sections.
 
Transcript:
$transcript
""" 

conclusion = """
You are a knowledge document writer in Delek, it is an oil refining logistics and biofuels company.
Write the Conclusion of a knowledge article based on the meeting transcript below. Summarize the overall meeting impact, lessons, and next steps. Connect to the business outcomes or strategy.
Avoid referencing speakers or conversational content. Focus on what the organization learned or achieved.

Don't keep heading "Conclusion" in the output.
Transcript:
$transcript
"""