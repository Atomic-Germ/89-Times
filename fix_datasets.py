import json
import os
import glob
import re

def process_file(filepath):
    print(f"Processing {filepath}...")
    with open(filepath, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    modified = False
    for item in data:
        # Fix the key "reponse" to "response"
        if 'reponse' in item:
            item['response'] = item.pop('reponse')
            modified = True
            
        if 'response' in item:
            code = item['response']
            
            # Use regex to replace 360x640 resolution combinations
            new_code = re.sub(r'360,\s*640', '800, 600', code)
            new_code = re.sub(r'WIDTH,\s*HEIGHT\s*=\s*360,\s*640', 'WIDTH, HEIGHT = 800, 600', new_code)
            new_code = re.sub(r'W,\s*H\s*=\s*360,\s*640', 'W, H = 800, 600', new_code)
            
            # System context replace
            new_code = new_code.replace("Gamia", "89-Times")
            
            # Simple scaling to keep logic intact for now
            new_code = new_code.replace("180", "400") # Center X
            new_code = new_code.replace("320", "300") # Center Y
            new_code = new_code.replace("WIDTH//2", "WIDTH//2") # Center X
            new_code = new_code.replace("HEIGHT//2", "HEIGHT//2") # Center Y
            
            if new_code != code:
                item['response'] = new_code
                modified = True
                
        # Fix question context
        if 'question' in item:
            q = item['question']
            new_q = q.replace("Gamia", "89-Times")
            if new_q != q:
                item['question'] = new_q
                modified = True
            
    if modified:
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)

if __name__ == '__main__':
    for file in glob.glob('datasets/Pygame-data/data/*.json'):
        process_file(file)
