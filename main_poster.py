"""
Content Automation for Sohail AI Tech Facebook Page.
Post immediately or generate AI-style tech tips.
"""
import sys
import random
from datetime import datetime
from fb_manager import FacebookManager

TECH_TIPS = [
    "AI Tip of the Day: Automate your email workflow with Python + Gmail API. Read, draft, and send — all with human approval. Start small, scale fast.",
    "Tech Insight: The best AI tools are the ones you build yourself. A simple Python script can replace expensive SaaS subscriptions for most automation tasks.",
    "Productivity Hack: Use file-based workflows for task management. Drop a file in a folder, let your AI employee process it. No databases needed.",
    "AI Fact: GPT wrappers are not AI products. Real AI automation means building pipelines that think, act, and wait for human approval before executing.",
    "Dev Tip: Never hardcode API keys. Use config files (like token.json) and keep secrets out of your codebase. Security first, always.",
    "Automation 101: The secret to 10x productivity? Build systems that work while you sleep. Python + cron + APIs = your 24/7 digital employee.",
    "AI Trend: Human-in-the-loop is not a limitation — it's a feature. The best AI systems keep humans in control while automating the boring parts.",
    "Tech Wisdom: You don't need a massive budget to build AI automation. Python is free. APIs have free tiers. Your time is the only investment.",
    "LinkedIn Tip: Consistency beats virality. Post one valuable insight every day and your network will grow organically. Let AI help you stay consistent.",
    "Future of Work: AI employees are not science fiction. I built one that reads my Gmail, drafts replies, posts on LinkedIn, and manages my Facebook page.",
    "Python Tip: The pathlib library is underrated. It makes file operations clean and cross-platform. Stop using os.path — switch to pathlib today.",
    "Startup Advice: Before building a product, build the automation. If you can automate your own workflow first, you understand what your customers need.",
    "AI Safety: Always add approval steps to your automation. Never let AI send emails, post on social media, or make payments without human review.",
    "Scaling Tip: Start with one automation, prove it works, then add the next. My AI employee started with file watching — now it manages Gmail, LinkedIn, and Facebook.",
    "Morning Motivation: Every line of code you write today is a system that works for you tomorrow. Build once, benefit forever.",
]


def generate_tech_tip() -> str:
    tip = random.choice(TECH_TIPS)
    day = datetime.now().strftime("%A")
    return f"🚀 {day} Tech Tip from Sohail AI Tech:\n\n{tip}\n\n#SohailAITech #AI #Automation #TechTips #Python"


def post_now(message: str):
    fb = FacebookManager()
    result = fb.post_text(message)
    if result["success"]:
        print(f"✅ Posted successfully — ID: {result['post_id']}")
    else:
        print(f"❌ Failed: {result['error']}")


def post_tech_tip():
    tip = generate_tech_tip()
    print(f"Generated tip:\n{tip}\n")
    post_now(tip)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        # Post custom message from command line
        message = " ".join(sys.argv[1:])
        post_now(message)
    else:
        # Post a random tech tip
        post_tech_tip()
