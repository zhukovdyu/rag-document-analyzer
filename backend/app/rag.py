import os
import shutil
from typing import Optional

from dotenv import load_dotenv
from langchain_community.document_loaders import Docx2txtLoader, PDFPlumberLoader, TextLoader
from langchain_community.vectorstores import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_openai import ChatOpenAI
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_classic.chains.retrieval_qa.base import RetrievalQA

load_dotenv()

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CHROMA_BASE_PATH = os.path.join(CURRENT_DIR, "..", "chroma_db")

class DocumentProcessor:
    def __init__(self):
        if not os.getenv("DEEPSEEK_API_KEY"):
            raise ValueError("DEEPSEEK_API_KEY not found. Check file .env")
            
        print("Loading Local Embedding Model... (Download once at the beginning)")
        self.embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
        
        self.llm = ChatOpenAI(
            model="deepseek-v4-flash",
            openai_api_key=os.getenv("DEEPSEEK_API_KEY"),
            openai_api_base="https://api.deepseek.com",
            max_tokens=1024
        )

    def _get_chroma_path(self, user_id: str, document_id: str) -> str:
        return os.path.join(CHROMA_BASE_PATH, user_id, document_id)

    def delete_document(self, user_id: str, document_id: str):
        chroma_path = self._get_chroma_path(user_id, document_id)
        if os.path.exists(chroma_path):
            shutil.rmtree(chroma_path)

    def process_document(self, file_path: str, user_id: str, document_id: str):
        chroma_path = self._get_chroma_path(user_id, document_id)
        if os.path.exists(chroma_path):
            shutil.rmtree(chroma_path)

        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".pdf":
            loader = PDFPlumberLoader(file_path)
        elif ext == ".docx":
            loader = Docx2txtLoader(file_path)
        elif ext == ".txt":
            loader = TextLoader(file_path, encoding="utf-8", autodetect_encoding=True)
        else:
            raise ValueError("File format not supported. Use PDF, DOCX, or TXT.")
            
        docs = loader.load()
        
        print(f"📄 Total Pages: {len(docs)}")
        if len(docs) > 0:
            print("🔍 Hint Page 1 (Cover):")
            print(docs[0].page_content[:500])

        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,
            chunk_overlap=200
        )
        splits = text_splitter.split_documents(docs)

        Chroma.from_documents(
            documents=splits,
            embedding=self.embeddings,
            persist_directory=chroma_path
        )
        return f"Success! {len(splits)} new text chunks learned."

    def get_qa_chain(self, user_id: str, document_id: str):
        chroma_path = self._get_chroma_path(user_id, document_id)
        if not os.path.exists(chroma_path):
            raise ValueError("Document context not found. Please upload and process a document first.")

        vector_store = Chroma(persist_directory=chroma_path, embedding_function=self.embeddings)
        retriever = vector_store.as_retriever(search_kwargs={"k": 10})

        qa_chain = RetrievalQA.from_chain_type(
            llm=self.llm,
            chain_type="stuff",
            retriever=retriever,
            return_source_documents=True
        )
        return qa_chain

    def ask_question(
        self,
        query: str,
        user_id: str,
        document_id: str,
        history: Optional[list] = None
    ):
        history = history or []
        final_query = query

        if history:
            chat_history_str = ""
            for chat in history[-4:]:
                role = "User" if chat["role"] == "user" else "Assistant"
                chat_history_str += f"{role}: {chat['content']}\n"

            prompt_rephrase = f"""
            Based on the following conversation history, turn the user's question into a complete question that can stand alone.
            Don't answer the question, just rewrite the question to make the subject clear.
            
            History:
            {chat_history_str}
            
            User Questions: {query}
            
            New Question (Complete):"""
            
            rephrased = self.llm.invoke(prompt_rephrase).content
            print(f"🔄 Rephrasing: '{query}' -> '{rephrased}'")
            final_query = rephrased

        chain = self.get_qa_chain(user_id=user_id, document_id=document_id)
        response = chain.invoke({"query": final_query})

        answer_text = response["result"]
        source_documents = response["source_documents"]
        list_sumber = []
        
        for doc in source_documents:
            file_name = os.path.basename(doc.metadata.get("source", "Dokumen"))
            if file_name.lower().endswith(".txt"):
                list_sumber.append(file_name)
            else:
                page_num = doc.metadata.get("page", 0) + 1
                list_sumber.append(f"{file_name} (Hal. {page_num})")
        
        unique_sources = list(set(list_sumber))
        
        return {
            "answer": answer_text,
            "sources": unique_sources,
            "debug_query": final_query
        }

    def analyze_grammar(self, text: str):
        prompt = f"Grammar analysis of the following text. Point out the wrong where and give the correct version:\n\n{text}"
        return self.llm.invoke(prompt).content

# Instance global
processor = DocumentProcessor()