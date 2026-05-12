MAGIC = b'.tr2'

OFFSET_MAGIC = 0x00
OFFSET_NAME = 0x08
OFFSET_DATA_BLOCK_BASE = 0x44   # DWORD: absolute file offset where data block begins
OFFSET_DATA_BLOCK_SIZE = 0x4C   # DWORD: total size of data block in bytes
OFFSET_STRING_COUNT = 0x54      # DWORD: number of strings

OFFSET_ENCODING = 0xB0
ENCODING_SIZE = 16  # bytes
NAME_SIZE = 56      # 0x08 to 0x3F

# Pointer table location is not fixed; it is found dynamically by scanning
# from 0xE0 forward for the DWORD equal to STRING_COUNT, then taking the
# next DWORD as ptr[0].  Fixed files use 0xF0, others use 0x100.
POINTER_TABLE_SCAN_START = 0xE0
POINTER_TABLE_SCAN_END = 0x120

DEFAULT_ENCODING = 'UTF-8'
