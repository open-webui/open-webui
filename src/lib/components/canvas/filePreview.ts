// What FilePreview shows for a file, by its name. A file that can't be shown has none.

const IMAGE = new Set(['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'ico', 'avif']);
const VIDEO = new Set(['mp4', 'webm', 'mov', 'ogv', 'avi', 'mkv']);
const AUDIO = new Set(['mp3', 'wav', 'ogg', 'oga', 'flac', 'm4a', 'aac', 'wma', 'opus']);
const SQLITE = new Set(['db', 'sqlite', 'sqlite3', 'db3']);
const MODEL = new Set(['glb', 'gltf', 'stl', 'obj', 'ply']);
const HTML = new Set(['html', 'htm']);
const MAX_TEXT_BYTES = 2 * 1024 * 1024;

export const extensionOf = (name: string) =>
	name.includes('.') ? name.split('.').pop()!.toLowerCase() : '';
export const isModelFile = (name: string) => MODEL.has(extensionOf(name));
export const isHtmlFile = (name: string) => HTML.has(extensionOf(name));

export type LoadedPreview = {
	fileImageUrl?: string;
	fileVideoUrl?: string;
	fileAudioUrl?: string;
	filePdfData?: ArrayBuffer;
	fileSqliteData?: ArrayBuffer;
	fileModelData?: ArrayBuffer;
	fileDocxData?: ArrayBuffer;
	fileOfficeSlides?: string[];
	excelWorkbook?: import('xlsx').WorkBook;
	selectedExcelSheet?: string;
	fileContent?: string;
};

/** An image, video or sound gets an object URL, for the caller to revoke. */
export const loadFilePreview = async (
	data: ArrayBuffer,
	name: string
): Promise<LoadedPreview | null> => {
	const extension = extensionOf(name);
	const url = () => URL.createObjectURL(new Blob([data]));
	if (IMAGE.has(extension)) return { fileImageUrl: url() };
	if (VIDEO.has(extension)) return { fileVideoUrl: url() };
	if (AUDIO.has(extension)) return { fileAudioUrl: url() };
	if (MODEL.has(extension)) return { fileModelData: data };
	if (SQLITE.has(extension)) return { fileSqliteData: data };
	if (extension === 'pdf') return { filePdfData: data };
	if (extension === 'docx') return { fileDocxData: data };
	if (extension === 'pptx') {
		const { pptxToImages } = await import('$lib/utils/pptxToHtml');
		return { fileOfficeSlides: (await pptxToImages(data)).images };
	}
	if (extension === 'xlsx' || extension === 'xls') {
		const { readExcelWorkbook } = await import('$lib/utils/excelToTable');
		const excelWorkbook = await readExcelWorkbook(data);
		return { excelWorkbook, selectedExcelSheet: excelWorkbook.SheetNames[0] ?? '' };
	}
	if (data.byteLength > MAX_TEXT_BYTES) return null;
	try {
		const fileContent = new TextDecoder('utf-8', { fatal: true }).decode(data);
		return fileContent.includes('\0') ? null : { fileContent };
	} catch {
		return null;
	}
};
