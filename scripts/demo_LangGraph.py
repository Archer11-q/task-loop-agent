"""LangGraph 官方文档 QuickStart 最小例"""

# 步骤 1：定义工具与模型
import os
from langchain.tools import tool
from langchain_deepseek import ChatDeepSeek

model=ChatDeepSeek(
    model="deepseek-flash",
    temperature=0,
    api_key=os.environ.get("LLM_API_KEY"),
    api_base=os.environ.get("LLM_BASE_URL"),
)