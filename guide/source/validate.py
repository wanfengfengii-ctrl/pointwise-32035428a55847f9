from collections.abc import Mapping


class InvalidRecording(ValueError):
    pass


def validate_recording(recording_id, accession, duration, subtitles):
    for label, value in (('录音号', recording_id), ('来件号', accession)):
        if not isinstance(value, str) or not value.strip():
            raise InvalidRecording(f'{label}不能为空')
        _validate_text(value)
    if type(duration) is not int or not 0 < duration < 2**63:
        raise InvalidRecording('录音时长须为有效的正整数秒')
    if not isinstance(subtitles, Mapping):
        raise InvalidRecording('逐秒字幕须为以源秒为键的对象')

    by_second = {}
    for key, text in subtitles.items():
        second = _source_second(key)
        if not 0 <= second < duration:
            raise InvalidRecording(f'源秒 {second} 超出录音范围')
        if second in by_second:
            raise InvalidRecording(f'源秒 {second} 重复')
        if not isinstance(text, str):
            raise InvalidRecording('字幕须为文字')
        _validate_text(text)
        by_second[second] = text
    return tuple(sorted(by_second.items()))


def _source_second(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        if len(value) <= 19 and str(int(value)) == value:
            return int(value)
    raise InvalidRecording('字幕刻度须为整数秒')


def _validate_text(value):
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise InvalidRecording('来件包含无效文字') from error
