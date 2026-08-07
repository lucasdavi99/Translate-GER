MAGIC = b'.tr2'

# ── Real GECV table/column format (confirmed against GECV's own reverse
#    engineering: https://github.com/HaoJun0823/GECV — GECV_EX/TR2/TR2Reader.cs
#    and TR2Writer.cs). The .tr2 file is a small "table" with one or more
#    named "columns"; a column typed ASCII/UTF-8/UTF-16/UTF-16LE with
#    array_size<=1 is a flat array of null-terminated strings (one per row),
#    which is what dialogue/caption files use. Everything else (numeric
#    columns, or string columns with multiple values per cell using the
#    0xFFFF-cursor indirection) is treated as opaque and preserved verbatim.
HEADER_SIZE = 0x40                 # magic+version+table_name+col_info_offset+col_info_count
TABLE_NAME_SIZE = 48
COLUMN_INDEX_ENTRY_SIZE = 20       # id:i32, offset:i32, magic:i32, csize:i32, usize:i32
COLUMN_HEADER_SIZE = 0x80          # name(48)+serial_left(8)+serial_right_version(8)+type(48)
                                    # +data_70_73(4)+data_74(1)+data_75(1)+array_size(2)
                                    # +data_78_7B(4)+cell_count(4)

STRING_TYPES = ('ASCII', 'UTF-8', 'UTF-16', 'UTF-16LE')
NUMERIC_TYPE_SIZES = {
    'INT8': 1, 'UINT8': 1,
    'INT16': 2, 'UINT16': 2,
    'INT32': 4, 'UINT32': 4,
    'FLOAT32': 4,
}

DEFAULT_ENCODING = 'UTF-8'
