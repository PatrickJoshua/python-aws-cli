#!venv/bin/python
import os
import re

input_file = r'C:\Users\10017780\dc-builder-tool\gateway_sources.txt'
output_file = 'gateway_sources_sanitized.txt'

unique_paths = set()

# Regex to identify date partitioning patterns (e.g., key=value)
date_partition_pattern = re.compile(r'[^/]+=[^/]+')

# Common file extensions to ignore
file_extensions = {'.parquet', '.csv', '.json', '.txt', '.avro', '.orc', '.gz', '.snappy', '.zip'}

if os.path.exists(input_file):
    with open(input_file, 'r', encoding='utf-8') as f:
        for line in f:
            # Clean up whitespace and common delimiters like commas and periods at the end
            # We use strip(' ,.') to remove trailing commas and dots
            clean_line = line.strip().strip(' ,.')
            if not clean_line or not clean_line.startswith('s3://'):
                continue
                
            # Sanitize wildcards
            clean_line = clean_line.replace('*', '')
            
            # Normalize trailing slash
            if not clean_line.endswith('/'):
                clean_line += '/'
            
            # Rule 1: Must have date partitioning (e.g., pxn_sync_dt=...)
            if not date_partition_pattern.search(clean_line):
                continue
                
            # Rule 2: Ignore actual files (i.e. with filename extension)
            temp_path = clean_line.rstrip('/')
            
            # If it ends with a known extension, it's a file
            if any(temp_path.lower().endswith(ext) for ext in file_extensions):
                continue
            
            # If the last segment has a dot and no equals sign, it's likely a file
            last_segment = temp_path.split('/')[-1]
            if '.' in last_segment and '=' not in last_segment:
                continue
                
            # Add to set for uniqueness
            unique_paths.add(clean_line)

# Sort for consistency
sorted_paths = sorted(list(unique_paths))

with open(output_file, 'w', encoding='utf-8') as f:
    for path in sorted_paths:
        f.write(path + "\n")

print(f"Sanitization complete. {len(sorted_paths)} unique paths saved to {output_file}")
