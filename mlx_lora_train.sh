#!/bin/bash
# mlx_lora_train.sh - A script to run MLX LoRA training on Mac Silicon

# You can train on 4-bit or 8-bit quantized models perfectly fine on MLX!
MODEL="mlx-community/gemma-4-e4b-it-8bit" # Swapped to your preferred model

echo "Starting MLX LoRA fine-tuning for 89-Times on Apple Silicon..."
echo "Base model: $MODEL"

# The mlx_lm.lora module handles the heavy lifting
# --train runs the training loop
# --model specifies the base model (will be downloaded if not local)
# --data points to the directory containing train.jsonl and valid.jsonl
# --batch-size 1 is safe for most Macs, increase to 2 or 4 if you have 32GB+ RAM
# --num-layers 16 means we attach adapters to the last 16 transformer blocks
# --iters 1000 is a good starting point for ~2000 examples

mlx_lm.lora \
    --model $MODEL \
    --train \
    --data . \
    --batch-size 1 \
    --num-layers 16 \
    --iters 1000 \
    --learning-rate 1e-5 \
    --adapter-path adapters_89times

echo "Training complete! Adapters saved to adapters_89times/"
echo ""
echo "To test the adapter:"
echo "mlx_lm.generate --model $MODEL --adapter-path adapters_89times --prompt 'Make a pong game'"
echo ""
echo "To fuse the adapter into a standalone model for the backend:"
echo "mlx_lm.fuse --model $MODEL --adapter-path adapters_89times --save-path 89times-custom-model"
