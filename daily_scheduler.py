"""
Daily Scheduler for Sohail AI Tech Facebook Page.
Posts one tech tip every day at 10:00 AM.
Runs as a background service.
"""
import time
import logging
from datetime import datetime

import schedule

from main_poster import generate_tech_tip
from fb_manager import FacebookManager

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

DAILY_POST_TIME = "10:00"


def daily_post():
    try:
        fb = FacebookManager()
        tip = generate_tech_tip()
        logging.info(f"Scheduled post triggered at {datetime.now().isoformat()}")
        logging.info(f"Content:\n{tip}\n")

        result = fb.post_text(tip)
        if result["success"]:
            logging.info(f"✅ Daily post published — ID: {result['post_id']}")
        else:
            logging.error(f"❌ Daily post failed: {result['error']}")

    except Exception as e:
        logging.error(f"Scheduler error: {e}")


if __name__ == "__main__":
    schedule.every().day.at(DAILY_POST_TIME).do(daily_post)

    print(f"🚀 Daily Scheduler STARTED for Sohail AI Tech")
    print(f"   Posting one tech tip every day at {DAILY_POST_TIME}")
    print(f"   Next run: {schedule.next_run()}")
    print(f"   Press Ctrl+C to stop")

    while True:
        schedule.run_pending()
        time.sleep(30)
