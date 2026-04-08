import json
import random

# Load the fixed train data
with open('datasets/Pygame-data/data/train.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

# Shuffle to ensure random distribution
random.seed(42)
random.shuffle(data)

# Split 95% train, 5% validation
split_idx = int(len(data) * 0.95)
train_data = data[:split_idx]
val_data = data[split_idx:]

def write_jsonl(filename, dataset):
    with open(filename, 'w', encoding='utf-8') as f:
        for item in dataset:
            # Format as standard Hugging Face Chat / ShareGPT format
            chat_format = {
                "messages": [
                    {
                        "role": "system",
                        "content": "You are 89-Times, an expert retro game developer. You write clean, self-contained Pygame scripts. Generate only the python code, no markdown formatting."
                    },
                    {
                        "role": "user",
                        "content": item["question"]
                    },
                    {
                        "role": "assistant",
                        "content": item["response"]
                    }
                ]
            }
            f.write(json.dumps(chat_format) + '\n')

write_jsonl('train.jsonl', train_data)
write_jsonl('valid.jsonl', val_data)
print(f"Created train.jsonl ({len(train_data)} examples) and valid.jsonl ({len(val_data)} examples)")
