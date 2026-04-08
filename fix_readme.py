with open('datasets/Pygame-data/README.md', 'r', encoding='utf-8') as f:
    readme = f.read()

readme = readme.replace('reponse', 'response')
readme = readme.replace('Gamia', '89-Times')

# Also fix the note about reponse
readme = readme.replace("> **Note:** The response field is named `response` (without the second 's') throughout the dataset.", "> **Note:** The response field was originally named `reponse` but was fixed to `response`.")

with open('datasets/Pygame-data/README.md', 'w', encoding='utf-8') as f:
    f.write(readme)
