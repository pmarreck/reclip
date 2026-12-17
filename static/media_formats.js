// Pure format labels for native downloads; never promise an automatic conversion.
function mediaFormatLabel(filename = '', mime = '') {
	const extension = String(filename).match(/(?:^|\.)([a-z0-9]{2,5})$/i)?.[1];
	if (extension) return extension.toUpperCase();
	const types = {
		'audio/wav': 'WAV', 'audio/x-wav': 'WAV', 'audio/ogg': 'OGG',
		'audio/webm': 'WEBM', 'video/webm': 'WEBM', 'audio/mp4': 'M4A',
		'video/mp4': 'MP4', 'audio/mpeg': 'MP3', 'audio/flac': 'FLAC',
		'audio/opus': 'OPUS',
	};
	return types[String(mime).split(';')[0].trim().toLowerCase()] || '';
}

if (typeof module !== 'undefined' && module.exports) module.exports = { mediaFormatLabel };
