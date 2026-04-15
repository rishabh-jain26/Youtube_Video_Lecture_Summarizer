from google.api_core.exceptions import InternalServerError
import streamlit as st
from dotenv import load_dotenv
import os
import re
import google.generativeai as genai
from youtube_transcript_api import YouTubeTranscriptApi
from fpdf import FPDF
from docx import Document
import tempfile
from googletrans import Translator
from gtts import gTTS
import time
import google.api_core.exceptions

# Load environment variables
load_dotenv()

api_key = os.getenv("GOOGLE_API_KEY")
if not api_key:
    st.error("API Key not found. Please provide a valid API Key.")
else:
    genai.configure(api_key=api_key)

# Function to retry API call in case of rate limits
def retry_api_call(func, *args, max_retries=5, delay=2, **kwargs):
    retries = 0
    while retries < max_retries:
        try:
            return func(*args, **kwargs)
        except (google.api_core.exceptions.ResourceExhausted, google.api_core.exceptions.InternalServerError, TimeoutError) as e:
            retries += 1
            st.warning(f"Retry {retries}/{max_retries} due to: {str(e)}. Retrying in {delay * retries} seconds...")
            time.sleep(delay * retries)  # Exponential backoff
            if retries == max_retries:
                st.error(f"Max retries reached. Error: {str(e)}")
                raise e


# Function to extract video ID from the provided YouTube URL
def extract_video_id(youtube_video_url):
    if "youtu.be" in youtube_video_url:
        return youtube_video_url.split("/")[-1].split("?")[0]
    elif "youtube.com" in youtube_video_url:
        return youtube_video_url.split("v=")[1].split("&")[0]
    else:
        raise ValueError("Invalid YouTube URL")

# Initialize the translator
translator = Translator()

def clean_text(text):
    # Preserve headings but remove unwanted HTML/Markdown
    text = re.sub(r'<u>(.*?)<\/u>', r'\033[1m\1\033[0m', text)  # Highlight <u> as bold
    text = re.sub(r'[#]+', '', text)  # Remove underscores and hashes
    cleaned_text = re.sub(r'<[^>]+>', '', text)  # Remove other HTML tags
    cleaned_text = re.sub(r'\s+', ' ', cleaned_text)  # Replace multiple spaces with a single space
    return text.replace("**", "").strip()

# Function to get transcript details
@st.cache_data
def extract_transcript_details(youtube_video_url):
    try:
        video_id = extract_video_id(youtube_video_url)
        transcript_data = YouTubeTranscriptApi.get_transcript(video_id, languages=['hi', 'en'])
        transcript = " ".join([item["text"] for item in transcript_data])
        return transcript
    except Exception as e:
        st.error("Failed to retrieve transcript. Please check if the video has a transcript in Hindi or English.")
        raise e

# Function to generate summary using the Gemini model
@st.cache_data
def generate_gemini_content(transcript_text, summary_length, summarization_level):
    model = genai.GenerativeModel("gemini-1.5-pro-latest")

    if summarization_level == 'Brief':
        summary_length = 150
        prompt = f"Summarize the transcript in 5-6 bullet points, focusing on key takeaways."

    elif summarization_level == 'Detailed':
        summary_length = 250
        prompt = f"Summarize the transcript in 10-12 bullet points, including key insights."

    elif summarization_level == 'In-Depth':
        summary_length = 350
        prompt = f"Summarize the transcript comprehensively in bullet points, covering all details and nuances."

    prompt = (
    "You are a YouTube video summarizer. Generate the summary as follows:\n"
    "1. Ensure headings are bold and underlined (use double underscores for underlining, e.g., __Heading__).\n"
    "2. The summary should be in bullet points under each heading, grouped in 2-3 sentences.\n"
    "3. The headings should not be in bullet point \n"
    f"The summary should be at least {summary_length} words, and ensure clarity and coherence."
    )


    response = model.generate_content(prompt + transcript_text)
    clean_summary = clean_text(response.text)  # Clean the text

    return clean_summary


# Function to create a PDF file
@st.cache_data
def create_pdf(content):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", size=12)

    pdf.set_font("Arial", 'B', size=16)
    pdf.cell(0, 10, "Generated Content", ln=True, align='C')
    pdf.ln(5)  # Line break

    pdf.set_font("Arial", size=12)

    # Ensure the content is encoded properly
    try:
        safe_content = content.encode('latin-1', 'replace').decode('latin-1')
        pdf.multi_cell(0, 10, safe_content, align='L')
    except Exception as e:
        st.error("Error in generating PDF content: {}".format(e))

    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as tmp_pdf:
        pdf.output(tmp_pdf.name)
        return tmp_pdf.name

# Function to create a Word file
@st.cache_data
def create_word_file(content):
    doc = Document()
    doc.add_heading('Generated Content', level=1)
    doc.add_paragraph(content)

    with tempfile.NamedTemporaryFile(delete=False, suffix='.docx') as tmp_word:
        doc.save(tmp_word.name)
        return tmp_word.name

# Function to translate to English
@st.cache_data
def translate_to_english(text):
    translation = translator.translate(text, dest='en')
    return translation.text

def clean_text_for_voice(text):
    # Remove headings or special formatting characters
    cleaned_text = re.sub(r'[_#*]+', ' ', text)  # Replace underscores with spaces
    cleaned_text = re.sub(r'\n+', ' ', cleaned_text)  # Replace newlines with spaces
    cleaned_text = cleaned_text.strip()

    # Split text into bullet points
    bullet_points = cleaned_text.split('\n')
    # Join with a suitable pause between bullet points
    formatted_text = " ".join(f"{bp.strip()}." for bp in bullet_points if bp.strip())
    
    return formatted_text


# Function to generate voice summary
def generate_voice_summary(summary):
    cleaned_summary = clean_text_for_voice(summary)

    tts = gTTS(text=cleaned_summary, lang='en', slow=False)  # Set slow to False for faster processing
    voice_file_path = tempfile.NamedTemporaryFile(delete=False, suffix='.mp3')
    tts.save(voice_file_path.name)
    return voice_file_path.name

# Function to generate an answer for a Q&A
@st.cache_data
def generate_answer(question, transcript):
    """
    Generate an answer based on the provided question and transcript.

    Parameters:
    question (str): The question to be answered based on the transcript.
    transcript (str): The text of the transcript for context.

    Returns:
    str: The cleaned answer generated by the model.
    """
    # Check if question and transcript are not empty
    if not question.strip() or not transcript.strip():
        raise ValueError("Both question and transcript must be provided.")

    try:
        model = genai.GenerativeModel("gemini-1.5-pro-latest")
        
        # Generate a summary of the transcript
        summary = generate_gemini_content(transcript)  # Implement this function based on your summarization logic

        # Construct a prompt to include the summary for broader context
        prompt = (f"Based on the following summary and transcript, answer the question:\n\n"
                  f"Summary: {summary}\n\n"
                  f"Transcript: {transcript}\n\n"
                  f"Question: {question}")

        # Call the API with retry logic
        response = retry_api_call(model.generate_content, prompt)

        # Clean the text before returning
        clean_answer = clean_text(response.text)
        return clean_answer
    
    except Exception as e:
        # Log the error for debugging
        print(f"Error generating answer: {e}")
        return "An error occurred while generating the answer."


# Function to generate quiz based on summary and transcript content
@st.cache_data
def generate_quiz(transcript_text, summary_text):
    model = genai.GenerativeModel("gemini-1.5-pro-latest")
    
    prompt = (
        f"Generate a quiz based on the following summary and transcript. "
        "Each question should have 4 answer options, and indicate the correct answer at the end. Limit to 10 questions.\n\n"
        f"Summary: {summary_text}\n\n"
        f"Transcript: {transcript_text}"
    )
    
    response = retry_api_call(model.generate_content, prompt)
    clean_quiz = clean_text(response.text)  # Clean the text
    return clean_quiz

# Define the layout using columns
col1, col2 = st.columns([1, 3])

# Left side: Menu for YouTube Summarizer, Q&A, and Quiz Generation
with col1:
    st.sidebar.title("Options")
    
    page = st.sidebar.radio("Choose a feature:", ("YouTube Summarizer", "Q&A with Video", "Generate Quiz"))

# Right side: Based on the user's selection, display different inputs
with col2:
    st.title("YouTube Video Summary, Q&A & Quiz Generator")

    if page == "YouTube Summarizer":
        st.subheader("YouTube Video Summarizer")
        youtube_link = st.text_input("Enter YouTube Video Link:")
        summarization_levels = {"Brief": "brief", "Detailed": "detailed", "In-Depth": "in-depth"}
        selected_level = st.selectbox("Choose summarization level:", list(summarization_levels.keys()))
        summary_length = st.slider("Select summary length (words):", 0, 300, 150)

        if st.button("Generate Summary"):
            with st.spinner("Fetching transcript..."):
                transcript_text = extract_transcript_details(youtube_link)

            if transcript_text:
                summary = generate_gemini_content(transcript_text, summary_length, summarization_levels[selected_level])
                summary_in_english = translate_to_english(summary)

                st.markdown("## Detailed Notes:")
                st.write(summary_in_english)

                pdf_file_path = create_pdf(summary_in_english)
                word_file_path = create_word_file(summary_in_english)

                with open(pdf_file_path, "rb") as pdf_file:
                    st.download_button(
                        label="Download Summary as PDF",
                        data=pdf_file,
                        file_name="summary.pdf",
                        mime="application/pdf"
                    )

                with open(word_file_path, "rb") as word_file:
                    st.download_button(
                        label="Download Summary as Word Document",
                        data=word_file,
                        file_name="summary.docx",
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    )

                voice_file_path = generate_voice_summary(summary_in_english)
                st.audio(voice_file_path)

                with open(voice_file_path, "rb") as voice_file:
                    st.download_button(
                        label="Download Voice Summary",
                        data=voice_file,
                        file_name="summary.mp3",
                        mime="audio/mpeg"
                    )

                def generate_summaries_and_voice(summary_in_english):
                    import threading

                    def voice_thread():
                        voice_summary_path = generate_voice_summary(summary_in_english)
                        return voice_summary_path

                    thread = threading.Thread(target=voice_thread)
                    thread.start()

    elif page == "Q&A with Video":
        st.subheader("Q&A with YouTube Video")
        youtube_link = st.text_input("Enter YouTube Video Link for Q&A:")
        question = st.text_input("Ask a question about the video:")

        if st.button("Get Answer"):
            if youtube_link and question:
                with st.spinner("Fetching transcript..."):
                    transcript_text = extract_transcript_details(youtube_link)

                if transcript_text:
                    answer = generate_answer(question, transcript_text)
                    answer_in_english = translate_to_english(answer)
                    st.markdown("## Answer:")
                    st.write(answer_in_english)
            else:
                st.error("Please provide both a valid YouTube link and a question.")

    elif page == "Generate Quiz":
        st.subheader("Generate Quiz from YouTube Video")
        youtube_link = st.text_input("Enter YouTube Video Link for Quiz:")

        if st.button("Generate Quiz"):
            with st.spinner("Fetching transcript..."):
                transcript_text = extract_transcript_details(youtube_link)

            if transcript_text:
                summary = generate_gemini_content(transcript_text, 250, "Detailed")
                summary_in_english = translate_to_english(summary)

                quiz_content = generate_quiz(transcript_text, summary_in_english)  # Call the function to get the quiz content
                st.markdown("## Quiz:")
                st.write(quiz_content)

                # Pass the actual quiz content to create PDF and Word files
                pdf_file_path = create_pdf(quiz_content)
                word_file_path = create_word_file(quiz_content)

                # PDF Download button
                with open(pdf_file_path, "rb") as pdf_file:
                    st.download_button(
                        label="Download Quiz as PDF",
                        data=pdf_file,
                        file_name="quiz.pdf",
                        mime="application/pdf"
                    )

                # Word Document Download button
                with open(word_file_path, "rb") as word_file:
                    st.download_button(
                        label="Download Quiz as Word Document",
                        data=word_file,
                        file_name="quiz.docx",
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    )
