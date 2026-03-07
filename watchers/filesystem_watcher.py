import time
from pathlib import Path
import shutil
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

class SimpleWatcher:
    def __init__(self):
        self.inbox = Path("Inbox")
        self.needs_action = Path("Needs_Action")
        self.inbox.mkdir(exist_ok=True)
        self.needs_action.mkdir(exist_ok=True)
        
    def run(self):
        print("🚀 Improved File System Watcher STARTED (WSL-friendly)")
        print("Drop files in Inbox/ - they will be moved automatically")
        print("Press Ctrl+C to stop")
        
        while True:
            try:
                for file in list(self.inbox.iterdir()):
                    if file.is_file():
                        timestamp = int(time.time())
                        new_name = f"FILE_{file.name}_{timestamp}.md"
                        dest = self.needs_action / new_name
                        
                        shutil.move(str(file), str(dest))
                        logging.info(f"✅ Moved: {file.name} → {new_name}")
                        
                        meta = dest.with_suffix('.txt')
                        meta.write_text(f"Original name: {file.name}\nMoved at: {time.ctime()}")
                        
            except Exception as e:
                logging.error(f"Error: {e}")
            
            time.sleep(2)

if __name__ == "__main__":
    SimpleWatcher().run()
