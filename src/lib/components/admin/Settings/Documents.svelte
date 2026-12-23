<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { config, socket } from '$lib/stores';
	import { getBackendConfig } from '$lib/apis';
	import { toast } from 'svelte-sonner';

	import { onMount, getContext, createEventDispatcher, tick } from 'svelte';

	const dispatch = createEventDispatcher();

	import {
		getQuerySettings,
		updateQuerySettings,
		resetVectorDB,
		getEmbeddingConfig,
		updateEmbeddingConfig,
		getRerankingConfig,
		updateRerankingConfig,
		getRAGConfig,
		updateRAGConfig,
		getReindexStatus,
		startReindex,
		stopReindex
	} from '$lib/apis/retrieval';

	import { deleteAllFiles } from '$lib/apis/files';

	import ResetUploadDirConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ResetVectorDBConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ReindexEmbeddingDataConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import Collapsible from '$lib/components/common/Collapsible.svelte';
	import AdminSettingField from './AdminSettingField.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import AdminSettingSaveButton from './AdminSettingSaveButton.svelte';
	import VectorCollectionsModal from './Documents/VectorCollectionsModal.svelte';
	import { getChangedKeys } from '$lib/utils';

	const i18n: any = getContext('i18n');

	let updateEmbeddingModelLoading = false;
	let updateRerankingModelLoading = false;

	let showResetConfirm = false;
	let showResetUploadDirConfirm = false;
	let showReindexConfirm = false;
	let showVectorCollections = false;
	// The running reindex, as its last progress event reported it.
	let reindex: { stage: string | null; done: number; total: number; failed: number } | null = null;
	let showEmbeddingAdvanced = false;
	let showExternalDocumentLoaderHeadersHint = false;

	let RAG_EMBEDDING_ENGINE = '';
	let RAG_EMBEDDING_MODEL = '';
	let RAG_EMBEDDING_QUERY_PREFIX = '';
	let RAG_EMBEDDING_CONTENT_PREFIX = '';
	let RAG_EMBEDDING_BATCH_SIZE = 1;
	let ENABLE_ASYNC_EMBEDDING = true;
	let RAG_EMBEDDING_CONCURRENT_REQUESTS = 0;

	let rerankingModel = '';

	let OpenAIUrl = '';
	let OpenAIKey = '';

	let AzureOpenAIUrl = '';
	let AzureOpenAIKey = '';
	let AzureOpenAIVersion = '';

	let OllamaUrl = '';
	let OllamaKey = '';

	let querySettings = {
		template: '',
		r: 0.0,
		k: 4,
		k_reranker: 4,
		hybrid: false
	};

	let RAGConfig: any = null;

	let savedConfig: Record<string, any> | null = null;

	export let dirty = false;
	$: dirty = getChangedKeys(savedConfig, settings).length > 0;
	$: embeddingSettings = {
		RAG_EMBEDDING_ENGINE,
		RAG_EMBEDDING_MODEL,
		RAG_EMBEDDING_QUERY_PREFIX,
		RAG_EMBEDDING_CONTENT_PREFIX,
		RAG_EMBEDDING_BATCH_SIZE,
		ENABLE_ASYNC_EMBEDDING,
		RAG_EMBEDDING_CONCURRENT_REQUESTS,
		RAG_OPENAI_API_BASE_URL: OpenAIUrl,
		RAG_OPENAI_API_KEY: OpenAIKey,
		RAG_OLLAMA_BASE_URL: OllamaUrl,
		RAG_OLLAMA_API_KEY: OllamaKey,
		RAG_AZURE_OPENAI_BASE_URL: AzureOpenAIUrl,
		RAG_AZURE_OPENAI_API_KEY: AzureOpenAIKey,
		RAG_AZURE_OPENAI_API_VERSION: AzureOpenAIVersion
	};
	$: settings = { ...RAGConfig, ...embeddingSettings };
	$: settingLabels = {
		CONTENT_EXTRACTION_ENGINE: $i18n.t('settings.admin.documents.contentExtractionEngine.label'),
		CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES: $i18n.t(
			'settings.admin.documents.supportedMediaMimeTypes.label'
		),
		PDF_EXTRACT_IMAGES: $i18n.t('settings.admin.documents.pdfExtractImagesOcr.label'),
		PDF_LOADER_MODE: $i18n.t('settings.admin.documents.pdfLoaderMode.label'),
		DATALAB_MARKER_API_BASE_URL: $i18n.t('settings.admin.documents.datalabMarkerApiBaseUrl.label'),
		DATALAB_MARKER_API_KEY: $i18n.t('settings.admin.documents.datalabMarkerApiKey.label'),
		DATALAB_MARKER_ADDITIONAL_CONFIG: $i18n.t('settings.admin.documents.additionalConfig.label'),
		DATALAB_MARKER_USE_LLM: $i18n.t('settings.admin.documents.useLlm.label'),
		DATALAB_MARKER_SKIP_CACHE: $i18n.t('settings.admin.documents.skipCache.label'),
		DATALAB_MARKER_FORCE_OCR: $i18n.t('settings.admin.documents.forceOcr.label'),
		DATALAB_MARKER_PAGINATE: $i18n.t('settings.admin.documents.paginate.label'),
		DATALAB_MARKER_STRIP_EXISTING_OCR: $i18n.t('settings.admin.documents.stripExistingOcr.label'),
		DATALAB_MARKER_DISABLE_IMAGE_EXTRACTION: $i18n.t(
			'settings.admin.documents.disableImageExtraction.label'
		),
		DATALAB_MARKER_FORMAT_LINES: $i18n.t('settings.admin.documents.formatLines.label'),
		DATALAB_MARKER_OUTPUT_FORMAT: $i18n.t('settings.admin.documents.outputFormat.label'),
		EXTERNAL_DOCUMENT_LOADER_URL: $i18n.t('settings.admin.documents.documentLoaderUrl.label'),
		EXTERNAL_DOCUMENT_LOADER_API_KEY: $i18n.t(
			'settings.admin.documents.externalDocumentLoaderApiKey.label'
		),
		EXTERNAL_DOCUMENT_LOADER_HEADERS: $i18n.t('settings.admin.documents.headers.label'),
		TIKA_SERVER_URL: $i18n.t('settings.admin.documents.tikaServerUrl.label'),
		TIKA_SERVER_VERSION: $i18n.t('settings.admin.documents.tikaServerVersion.label'),
		DOCLING_SERVER_URL: $i18n.t('settings.admin.documents.doclingServerUrl.label'),
		DOCLING_API_KEY: $i18n.t('settings.admin.documents.doclingApiKey.label'),
		DOCLING_API_TIMEOUT: $i18n.t('settings.admin.documents.doclingApiTimeout.label'),
		DOCLING_PARAMS: $i18n.t('settings.admin.documents.doclingParams.label'),
		DOCUMENT_INTELLIGENCE_ENDPOINT: $i18n.t('settings.admin.documents.endpoint.label'),
		DOCUMENT_INTELLIGENCE_KEY: $i18n.t('settings.admin.documents.documentIntelligenceKey.label'),
		DOCUMENT_INTELLIGENCE_MODEL: $i18n.t(
			'settings.admin.documents.documentIntelligenceModel.label'
		),
		MISTRAL_OCR_API_BASE_URL: $i18n.t('settings.admin.documents.mistralOcrApiBaseUrl.label'),
		MISTRAL_OCR_API_KEY: $i18n.t('settings.admin.documents.mistralOcrApiKey.label'),
		MISTRAL_OCR_USE_BASE64: $i18n.t('settings.admin.documents.useBase64.label'),
		MISTRAL_OCR_PARAMS: $i18n.t('settings.admin.documents.mistralOcrParams.label'),
		PADDLEOCR_VL_BASE_URL: $i18n.t('settings.admin.documents.paddleocrVlBaseUrl.label'),
		PADDLEOCR_VL_TOKEN: $i18n.t('settings.admin.documents.apiToken.label'),
		MINERU_API_MODE: $i18n.t('settings.admin.documents.apiMode.label'),
		MINERU_API_URL: $i18n.t('settings.admin.documents.apiUrl.label'),
		MINERU_API_KEY: $i18n.t('settings.admin.documents.mineruApiKey.label'),
		MINERU_API_TIMEOUT: $i18n.t('settings.admin.documents.apiTimeout.label'),
		MINERU_PARAMS: $i18n.t('settings.admin.documents.mineruParams.label'),
		MINERU_FILE_EXTENSIONS: $i18n.t('settings.admin.documents.fileExtensions.label'),
		BYPASS_EMBEDDING_AND_RETRIEVAL: $i18n.t(
			'settings.admin.documents.bypassEmbeddingAndRetrieval.label'
		),
		TEXT_SPLITTER: $i18n.t('settings.admin.documents.textSplitter.label'),
		TIKTOKEN_ENCODING_NAME: $i18n.t('settings.admin.documents.tiktokenEncoding.label'),
		RAG_TOKENIZER_MODEL: $i18n.t('settings.admin.documents.tokenizerModel.label'),
		ENABLE_MARKDOWN_HEADER_TEXT_SPLITTER: $i18n.t(
			'settings.admin.documents.markdownHeaderTextSplitter.label'
		),
		CHUNK_SIZE: $i18n.t('settings.admin.documents.chunkSize.label'),
		CHUNK_OVERLAP: $i18n.t('settings.admin.documents.chunkOverlap.label'),
		CHUNK_MIN_SIZE_TARGET: $i18n.t('settings.admin.documents.chunkMinSizeTarget.label'),
		RAG_EMBEDDING_ENGINE: $i18n.t('settings.admin.documents.embeddingModelEngine.label'),
		RAG_OPENAI_API_BASE_URL: $i18n.t('settings.admin.documents.openaiurl.label'),
		RAG_OPENAI_API_KEY: $i18n.t('settings.admin.documents.openaikey.label'),
		RAG_OLLAMA_BASE_URL: $i18n.t('settings.admin.documents.ollamaurl.label'),
		RAG_OLLAMA_API_KEY: $i18n.t('settings.admin.documents.ollamakey.label'),
		RAG_AZURE_OPENAI_BASE_URL: $i18n.t('settings.admin.documents.azureopenaiurl.label'),
		RAG_AZURE_OPENAI_API_KEY: $i18n.t('settings.admin.documents.azureopenaikey.label'),
		RAG_AZURE_OPENAI_API_VERSION: $i18n.t('settings.admin.documents.version.label'),
		RAG_EMBEDDING_MODEL: $i18n.t('settings.admin.documents.embeddingModel.label'),
		RAG_EMBEDDING_BATCH_SIZE: $i18n.t('settings.admin.documents.embeddingBatchSize.label'),
		ENABLE_ASYNC_EMBEDDING: $i18n.t('settings.admin.documents.asyncEmbeddingProcessing.label'),
		RAG_EMBEDDING_CONCURRENT_REQUESTS: $i18n.t(
			'settings.admin.documents.embeddingConcurrentRequests.label'
		),
		RAG_EMBEDDING_QUERY_PREFIX: $i18n.t('settings.admin.documents.embeddingQueryPrefix.label'),
		RAG_EMBEDDING_CONTENT_PREFIX: $i18n.t('settings.admin.documents.embeddingContentPrefix.label'),
		RAG_FULL_TEXT_THRESHOLD_TYPE: $i18n.t('settings.admin.documents.fullTextThresholdType.label'),
		RAG_FULL_TEXT_THRESHOLD:
			RAGConfig?.RAG_FULL_TEXT_THRESHOLD_TYPE === 'token'
				? $i18n.t('settings.admin.documents.fullTextTokenThreshold.label')
				: $i18n.t('settings.admin.documents.fullTextCharThreshold.label'),
		RAG_FULL_CONTEXT: $i18n.t('settings.admin.documents.fullContextMode.label'),
		ENABLE_RAG_HYBRID_SEARCH: $i18n.t('settings.admin.documents.hybridSearch.label'),
		ENABLE_RAG_HYBRID_SEARCH_ENRICHED_TEXTS: $i18n.t(
			'settings.admin.documents.enrichHybridSearchText.label'
		),
		RAG_RERANKING_ENGINE: $i18n.t('settings.admin.documents.rerankingEngine.label'),
		RAG_EXTERNAL_RERANKER_URL: $i18n.t('settings.admin.documents.ragExternalRerankerUrl.label'),
		RAG_EXTERNAL_RERANKER_API_KEY: $i18n.t(
			'settings.admin.documents.ragExternalRerankerApiKey.label'
		),
		RAG_EXTERNAL_RERANKER_TIMEOUT: $i18n.t(
			'settings.admin.documents.ragExternalRerankerTimeout.label'
		),
		RAG_RERANKING_MODEL: $i18n.t('settings.admin.documents.rerankingModel.label'),
		RAG_RERANKING_BATCH_SIZE: $i18n.t('settings.admin.documents.rerankingBatchSize.label'),
		TOP_K: $i18n.t('settings.admin.documents.topK.label'),
		TOP_K_RERANKER: $i18n.t('settings.admin.documents.topKReranker.label'),
		RELEVANCE_THRESHOLD: $i18n.t('settings.admin.documents.relevanceThreshold.label'),
		HYBRID_BM25_WEIGHT: $i18n.t('settings.admin.documents.bm25Weight.label'),
		RAG_TEMPLATE: $i18n.t('settings.admin.documents.ragTemplate.label'),
		ALLOWED_FILE_EXTENSIONS: $i18n.t('settings.admin.documents.allowedFileExtensions.label'),
		FILE_MAX_SIZE: $i18n.t('settings.admin.documents.maxUploadSize.label'),
		FILE_MAX_COUNT: $i18n.t('settings.admin.documents.maxUploadCount.label'),
		KNOWLEDGE_MAX_UPLOAD_COUNT: $i18n.t('settings.admin.documents.knowledgeMaxUploadCount.label'),
		KNOWLEDGE_MAX_FILE_SIZE: $i18n.t('settings.admin.documents.knowledgeMaxSize.label'),
		KNOWLEDGE_MAX_FILE_COUNT: $i18n.t('settings.admin.documents.knowledgeMaxCount.label'),
		FILE_IMAGE_COMPRESSION_WIDTH: $i18n.t('settings.admin.documents.imageCompressionWidth.label'),
		FILE_IMAGE_COMPRESSION_HEIGHT: $i18n.t('settings.admin.documents.imageCompressionHeight.label'),
		ENABLE_GOOGLE_DRIVE_INTEGRATION: $i18n.t('settings.admin.documents.googleDrive.label'),
		ENABLE_ONEDRIVE_INTEGRATION: $i18n.t('settings.admin.documents.onedrive.label')
	};
	const sensitiveKeys = [
		'DATALAB_MARKER_API_KEY',
		'EXTERNAL_DOCUMENT_LOADER_API_KEY',
		'DOCLING_API_KEY',
		'DOCUMENT_INTELLIGENCE_KEY',
		'MISTRAL_OCR_API_KEY',
		'PADDLEOCR_VL_TOKEN',
		'MINERU_API_KEY',
		'RAG_OPENAI_API_KEY',
		'RAG_OLLAMA_API_KEY',
		'RAG_AZURE_OPENAI_API_KEY',
		'RAG_EXTERNAL_RERANKER_API_KEY'
	];
	const inputClass =
		'w-full h-7 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const actionButtonClass =
		'shrink-0 text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0';
	const textareaClass =
		'w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 py-1.5 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';

	const embeddingModelUpdateHandler = async () => {
		if (updateEmbeddingModelLoading) return;
		if (RAG_EMBEDDING_ENGINE === 'ollama' && RAG_EMBEDDING_MODEL === '') {
			toast.error(
				$i18n.t(
					'Model filesystem path detected. Model shortname is required for update, cannot continue.'
				)
			);
			return;
		}

		if (RAG_EMBEDDING_ENGINE === 'openai' && RAG_EMBEDDING_MODEL === '') {
			toast.error(
				$i18n.t(
					'Model filesystem path detected. Model shortname is required for update, cannot continue.'
				)
			);
			return;
		}

		if (
			RAG_EMBEDDING_ENGINE === 'azure_openai' &&
			(AzureOpenAIKey === '' || AzureOpenAIUrl === '' || AzureOpenAIVersion === '')
		) {
			toast.error($i18n.t('OpenAI URL/Key required.'));
			return;
		}

		console.debug('Update embedding model attempt:', {
			RAG_EMBEDDING_ENGINE,
			RAG_EMBEDDING_MODEL,
			RAG_EMBEDDING_BATCH_SIZE,
			ENABLE_ASYNC_EMBEDDING,
			RAG_EMBEDDING_CONCURRENT_REQUESTS
		});

		updateEmbeddingModelLoading = true;
		const payload: Parameters<typeof updateEmbeddingConfig>[1] = {
			RAG_EMBEDDING_ENGINE: RAG_EMBEDDING_ENGINE,
			RAG_EMBEDDING_MODEL: RAG_EMBEDDING_MODEL,
			RAG_EMBEDDING_QUERY_PREFIX,
			RAG_EMBEDDING_CONTENT_PREFIX,
			RAG_EMBEDDING_BATCH_SIZE: RAG_EMBEDDING_BATCH_SIZE,
			ENABLE_ASYNC_EMBEDDING: ENABLE_ASYNC_EMBEDDING,
			RAG_EMBEDDING_CONCURRENT_REQUESTS: RAG_EMBEDDING_CONCURRENT_REQUESTS
		};

		if (RAG_EMBEDDING_ENGINE === 'ollama') {
			payload.ollama_config = {
				key: OllamaKey,
				url: OllamaUrl
			};
		} else if (RAG_EMBEDDING_ENGINE === 'openai') {
			payload.openai_config = {
				key: OpenAIKey,
				url: OpenAIUrl
			};
		} else if (RAG_EMBEDDING_ENGINE === 'azure_openai') {
			payload.azure_openai_config = {
				key: AzureOpenAIKey,
				url: AzureOpenAIUrl,
				version: AzureOpenAIVersion
			};
		}

		const res = await updateEmbeddingConfig(getAccessToken(), payload).catch(async (error) => {
			toast.error(`${error}`);
			await setEmbeddingConfig();
			return null;
		});
		updateEmbeddingModelLoading = false;

		if (res) {
			console.debug('embeddingModelUpdateHandler:', res);
			savedConfig = { ...savedConfig, ...structuredClone(embeddingSettings) };
		}
	};

	const submitHandler = async () => {
		if (
			RAGConfig.CONTENT_EXTRACTION_ENGINE === 'external' &&
			RAGConfig.EXTERNAL_DOCUMENT_LOADER_URL === ''
		) {
			toast.error($i18n.t('External Document Loader URL required.'));
			return;
		}
		if (RAGConfig.EXTERNAL_DOCUMENT_LOADER_HEADERS) {
			try {
				const headers = JSON.parse(RAGConfig.EXTERNAL_DOCUMENT_LOADER_HEADERS);
				if (headers === null || typeof headers !== 'object' || Array.isArray(headers)) {
					throw new Error('Headers must be a valid JSON object');
				}
				RAGConfig.EXTERNAL_DOCUMENT_LOADER_HEADERS = JSON.stringify(headers, null, 2);
			} catch (error) {
				toast.error($i18n.t('Headers must be a valid JSON object'));
				return;
			}
		}
		if (RAGConfig.CONTENT_EXTRACTION_ENGINE === 'tika' && RAGConfig.TIKA_SERVER_URL === '') {
			toast.error($i18n.t('Tika Server URL required.'));
			return;
		}
		if (RAGConfig.CONTENT_EXTRACTION_ENGINE === 'docling' && RAGConfig.DOCLING_SERVER_URL === '') {
			toast.error($i18n.t('Docling Server URL required.'));
			return;
		}
		if (
			RAGConfig.CONTENT_EXTRACTION_ENGINE === 'datalab_marker' &&
			RAGConfig.DATALAB_MARKER_ADDITIONAL_CONFIG &&
			RAGConfig.DATALAB_MARKER_ADDITIONAL_CONFIG.trim() !== ''
		) {
			try {
				JSON.parse(RAGConfig.DATALAB_MARKER_ADDITIONAL_CONFIG);
			} catch (e) {
				toast.error($i18n.t('Invalid JSON format in Additional Config'));
				return;
			}
		}

		if (
			RAGConfig.CONTENT_EXTRACTION_ENGINE === 'document_intelligence' &&
			RAGConfig.DOCUMENT_INTELLIGENCE_ENDPOINT === ''
		) {
			toast.error($i18n.t('Document Intelligence endpoint required.'));
			return;
		}
		if (
			RAGConfig.CONTENT_EXTRACTION_ENGINE === 'mistral_ocr' &&
			RAGConfig.MISTRAL_OCR_API_KEY === ''
		) {
			toast.error($i18n.t('Mistral OCR API Key required.'));
			return;
		}
		if (
			RAGConfig.CONTENT_EXTRACTION_ENGINE === 'paddleocr_vl' &&
			RAGConfig.PADDLEOCR_VL_BASE_URL === ''
		) {
			toast.error($i18n.t('PaddleOCR-vl API URL required.'));
			return;
		}

		if (
			RAGConfig.CONTENT_EXTRACTION_ENGINE === 'mineru' &&
			RAGConfig.MINERU_API_MODE === 'cloud' &&
			RAGConfig.MINERU_API_KEY === ''
		) {
			toast.error($i18n.t('MinerU API Key required for Cloud API mode.'));
			return;
		}

		if (!RAGConfig.BYPASS_EMBEDDING_AND_RETRIEVAL) {
			await embeddingModelUpdateHandler();
		}

		if (RAGConfig.DOCLING_PARAMS) {
			try {
				JSON.parse(RAGConfig.DOCLING_PARAMS);
			} catch (e) {
				toast.error(
					$i18n.t('Invalid JSON format in {{NAME}}', {
						NAME: $i18n.t('Docling Parameters')
					})
				);
				return;
			}
		}
		if (RAGConfig.MINERU_PARAMS) {
			try {
				JSON.parse(RAGConfig.MINERU_PARAMS);
			} catch (e) {
				toast.error($i18n.t('Invalid JSON format in MinerU Parameters'));
				return;
			}
		}
		if (RAGConfig.MISTRAL_OCR_PARAMS) {
			try {
				JSON.parse(RAGConfig.MISTRAL_OCR_PARAMS);
			} catch {
				toast.error(
					$i18n.t('Invalid JSON format in {{NAME}}', {
						NAME: $i18n.t('Mistral OCR Parameters')
					})
				);
				return;
			}
		}

		try {
			const res = await updateRAGConfig(getAccessToken(), {
				...RAGConfig,
				// Convert null (from cleared number inputs) to empty string so the backend
				// can distinguish "clear this field" from "don't change this field"
				FILE_MAX_SIZE: RAGConfig.FILE_MAX_SIZE ?? '',
				FILE_MAX_COUNT: RAGConfig.FILE_MAX_COUNT ?? '',
				KNOWLEDGE_MAX_UPLOAD_COUNT: RAGConfig.KNOWLEDGE_MAX_UPLOAD_COUNT ?? '',
				KNOWLEDGE_MAX_FILE_COUNT: RAGConfig.KNOWLEDGE_MAX_FILE_COUNT ?? '',
				KNOWLEDGE_MAX_FILE_SIZE: RAGConfig.KNOWLEDGE_MAX_FILE_SIZE ?? '',
				FILE_IMAGE_COMPRESSION_WIDTH: RAGConfig.FILE_IMAGE_COMPRESSION_WIDTH ?? '',
				FILE_IMAGE_COMPRESSION_HEIGHT: RAGConfig.FILE_IMAGE_COMPRESSION_HEIGHT ?? '',
				RAG_EXTERNAL_RERANKER_TIMEOUT: String(RAGConfig.RAG_EXTERNAL_RERANKER_TIMEOUT ?? ''),
				ALLOWED_FILE_EXTENSIONS: RAGConfig.ALLOWED_FILE_EXTENSIONS.split(',')
					.map((ext) => ext.trim())
					.filter((ext) => ext !== ''),
				DOCLING_PARAMS:
					typeof RAGConfig.DOCLING_PARAMS === 'string' && RAGConfig.DOCLING_PARAMS.trim() !== ''
						? JSON.parse(RAGConfig.DOCLING_PARAMS)
						: {},
				EXTERNAL_DOCUMENT_LOADER_HEADERS:
					typeof RAGConfig.EXTERNAL_DOCUMENT_LOADER_HEADERS === 'string' &&
					RAGConfig.EXTERNAL_DOCUMENT_LOADER_HEADERS.trim() !== ''
						? JSON.parse(RAGConfig.EXTERNAL_DOCUMENT_LOADER_HEADERS)
						: {},
				CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES:
					RAGConfig.CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES === null
						? undefined
						: RAGConfig.CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES.split(',')
								.map((mimeType: string) => mimeType.trim())
								.filter((mimeType: string) => mimeType !== ''),
				MISTRAL_OCR_PARAMS:
					typeof RAGConfig.MISTRAL_OCR_PARAMS === 'string' &&
					RAGConfig.MISTRAL_OCR_PARAMS.trim() !== ''
						? JSON.parse(RAGConfig.MISTRAL_OCR_PARAMS)
						: {},
				MINERU_PARAMS:
					typeof RAGConfig.MINERU_PARAMS === 'string' && RAGConfig.MINERU_PARAMS.trim() !== ''
						? JSON.parse(RAGConfig.MINERU_PARAMS)
						: {},
				MINERU_FILE_EXTENSIONS: RAGConfig.MINERU_FILE_EXTENSIONS.split(',')
					.map((ext) => ext.trim())
					.filter((ext) => ext !== '')
			});
			if (!res) throw new Error($i18n.t('Failed to update settings'));
			config.set(await getBackendConfig());
			savedConfig = { ...savedConfig, ...structuredClone(RAGConfig) };
			dispatch('save');
		} catch (error) {
			toast.error(
				error instanceof Error
					? error.message
					: Array.isArray(error)
						? error.map((entry) => entry.msg).join('\n')
						: String(error)
			);
		}
	};

	const setEmbeddingConfig = async () => {
		const embeddingConfig = await getEmbeddingConfig(getAccessToken());

		if (embeddingConfig) {
			RAG_EMBEDDING_ENGINE = embeddingConfig.RAG_EMBEDDING_ENGINE;
			RAG_EMBEDDING_MODEL = embeddingConfig.RAG_EMBEDDING_MODEL;
			RAG_EMBEDDING_QUERY_PREFIX = embeddingConfig.RAG_EMBEDDING_QUERY_PREFIX ?? '';
			RAG_EMBEDDING_CONTENT_PREFIX = embeddingConfig.RAG_EMBEDDING_CONTENT_PREFIX ?? '';
			showEmbeddingAdvanced = Boolean(RAG_EMBEDDING_QUERY_PREFIX || RAG_EMBEDDING_CONTENT_PREFIX);
			RAG_EMBEDDING_BATCH_SIZE = embeddingConfig.RAG_EMBEDDING_BATCH_SIZE ?? 1;
			ENABLE_ASYNC_EMBEDDING = embeddingConfig.ENABLE_ASYNC_EMBEDDING ?? true;
			RAG_EMBEDDING_CONCURRENT_REQUESTS = embeddingConfig.RAG_EMBEDDING_CONCURRENT_REQUESTS ?? 0;

			OpenAIKey = embeddingConfig.openai_config.key ?? '';
			OpenAIUrl = embeddingConfig.openai_config.url ?? '';

			OllamaKey = embeddingConfig.ollama_config.key ?? '';
			OllamaUrl = embeddingConfig.ollama_config.url ?? '';

			AzureOpenAIKey = embeddingConfig.azure_openai_config.key ?? '';
			AzureOpenAIUrl = embeddingConfig.azure_openai_config.url ?? '';
			AzureOpenAIVersion = embeddingConfig.azure_openai_config.version ?? '';
		}
	};
	onMount(async () => {
		await setEmbeddingConfig();

		const config = await getRAGConfig(getAccessToken());
		config.ALLOWED_FILE_EXTENSIONS = (config?.ALLOWED_FILE_EXTENSIONS ?? []).join(', ');

		config.DOCLING_PARAMS =
			typeof config.DOCLING_PARAMS === 'object'
				? JSON.stringify(config.DOCLING_PARAMS ?? {}, null, 2)
				: config.DOCLING_PARAMS;

		config.MINERU_PARAMS =
			typeof config.MINERU_PARAMS === 'object'
				? JSON.stringify(config.MINERU_PARAMS ?? {}, null, 2)
				: config.MINERU_PARAMS;

		config.MISTRAL_OCR_PARAMS =
			typeof config.MISTRAL_OCR_PARAMS === 'object'
				? JSON.stringify(config.MISTRAL_OCR_PARAMS ?? {}, null, 2)
				: config.MISTRAL_OCR_PARAMS;

		config.EXTERNAL_DOCUMENT_LOADER_HEADERS =
			typeof config.EXTERNAL_DOCUMENT_LOADER_HEADERS === 'object'
				? Object.keys(config.EXTERNAL_DOCUMENT_LOADER_HEADERS ?? {}).length > 0
					? JSON.stringify(config.EXTERNAL_DOCUMENT_LOADER_HEADERS, null, 2)
					: ''
				: config.EXTERNAL_DOCUMENT_LOADER_HEADERS;

		config.MINERU_FILE_EXTENSIONS = (config?.MINERU_FILE_EXTENSIONS ?? ['pdf']).join(', ');
		config.CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES =
			config?.CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES?.join(', ') ?? null;
		config.RAG_TOKENIZER_MODEL = config?.RAG_TOKENIZER_MODEL ?? '';

		RAGConfig = config;

		await tick();
		savedConfig = structuredClone(settings);
	});

	const reindexStageLabel = (stage: string | null) =>
		({
			memories: $i18n.t('memories'),
			knowledge_metadata: $i18n.t('knowledge search'),
			knowledge_files: $i18n.t('knowledge files'),
			unlinked_files: $i18n.t('other files')
		})[stage ?? ''] ?? '';

	$: reindexProgress = !reindex
		? ''
		: !reindex.total
			? $i18n.t('Reindexing {{stage}}…', { stage: reindexStageLabel(reindex.stage) })
			: [
					$i18n.t('Reindexing {{stage}}: {{done}} of {{total}}', {
						stage: reindexStageLabel(reindex.stage),
						done: reindex.done,
						total: reindex.total
					}),
					reindex.failed ? $i18n.t('{{count}} failed', { count: reindex.failed }) : ''
				]
					.filter(Boolean)
					.join(' · ');

	onMount(() => {
		getReindexStatus(getAccessToken())
			.then((res) => {
				if (res?.running) reindex ??= { stage: null, done: 0, total: 0, failed: 0 };
			})
			.catch(() => {});

		const onReindexProgress = ({
			status,
			...progress
		}: {
			status: string;
			stage: string | null;
			done: number;
			total: number;
			failed: number;
		}) => {
			if (status === 'running') {
				reindex = progress;
				return;
			}

			reindex = null;
			if (status === 'done' && progress.failed) {
				toast.warning(
					$i18n.t('Reindex finished with {{count}} failures. Check the server logs.', {
						count: progress.failed
					})
				);
			} else if (status === 'done') {
				toast.success($i18n.t('Reindex complete'));
			} else if (status === 'stopped') {
				toast.info($i18n.t('Reindex stopped. Run it again to rebuild the remaining vectors.'));
			} else {
				toast.error($i18n.t('Reindex failed. Check the server logs.'));
			}
		};

		$socket?.on('reindex:progress', onReindexProgress);
		return () => $socket?.off('reindex:progress', onReindexProgress);
	});
</script>

<ResetUploadDirConfirmDialog
	bind:show={showResetUploadDirConfirm}
	on:confirm={async () => {
		const res = await deleteAllFiles(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Success'));
		}
	}}
/>

<ResetVectorDBConfirmDialog
	bind:show={showResetConfirm}
	on:confirm={async () => {
		const res = await resetVectorDB(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Success'));
		}
	}}
/>

<VectorCollectionsModal bind:show={showVectorCollections} />

<ReindexEmbeddingDataConfirmDialog
	bind:show={showReindexConfirm}
	title={$i18n.t('Reindex Embedding Data')}
	message={$i18n.t(
		'Rebuild memory, knowledge search, and file vectors with the current embedding model. It runs in the background; search may return partial results until it finishes.'
	)}
	on:confirm={async () => {
		const res = await startReindex(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (res) {
			reindex ??= { stage: null, done: 0, total: 0, failed: 0 };
		}
	}}
/>

<form
	class="flex h-full flex-col justify-between text-sm"
	on:submit|preventDefault={() => {
		submitHandler();
	}}
>
	{#if $config?.features?.slim === true}
		<p class="mb-4 text-xs text-base-500">
			{$i18n.t(
				'Slim requires external services for embeddings, vector storage, and document extraction. Basic text files can be read locally.'
			)}
		</p>
	{/if}

	{#if RAGConfig}
		<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
			<AdminSettingSection
				title={$i18n.t('settings.admin.documents.sections.contentExtraction.title')}
				first
			>
				<AdminSettingRow
					label={$i18n.t('settings.admin.documents.contentExtractionEngine.label')}
					description={$i18n.t('settings.admin.documents.contentExtractionEngine.description')}
					let:labelId
				>
					<SettingsSelect
						id={`${labelId}-control`}
						bind:value={RAGConfig.CONTENT_EXTRACTION_ENGINE}
					>
						<option value=""
							>{$config?.features?.slim === true
								? $i18n.t('Basic text only')
								: $i18n.t('Default')}</option
						>
						<option value="external">{$i18n.t('External')}</option>
						<option value="tika">{$i18n.t('Tika')}</option>
						<option value="docling">{$i18n.t('Docling')}</option>
						<option value="datalab_marker">{$i18n.t('Datalab Marker API')}</option>
						<option value="document_intelligence">{$i18n.t('Document Intelligence')}</option>
						<option value="mistral_ocr">{$i18n.t('Mistral OCR')}</option>
						<option value="paddleocr_vl">{$i18n.t('PaddleOCR-vl')}</option>
						<option value="mineru">{$i18n.t('MinerU')}</option>
					</SettingsSelect>
				</AdminSettingRow>

				<AdminSettingField
					label={$i18n.t('settings.admin.documents.supportedMediaMimeTypes.label')}
					description={$i18n.t('settings.admin.documents.supportedMediaMimeTypes.description')}
					forId="supported-media-mime-types"
				>
					<input
						id="supported-media-mime-types"
						class={inputClass}
						placeholder={$i18n.t('image/*, video/*')}
						bind:value={RAGConfig.CONTENT_EXTRACTION_SUPPORTED_MEDIA_MIME_TYPES}
					/>
				</AdminSettingField>

				{#if RAGConfig.CONTENT_EXTRACTION_ENGINE === '' && $config?.features?.slim !== true}
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.pdfExtractImagesOcr.label')}
						description={$i18n.t('settings.admin.documents.pdfExtractImagesOcr.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.PDF_EXTRACT_IMAGES} ariaLabelledbyId={labelId} />
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.pdfLoaderMode.label')}
						description={$i18n.t('settings.admin.documents.pdfLoaderMode.description')}
						let:labelId
					>
						<SettingsSelect id={`${labelId}-control`} bind:value={RAGConfig.PDF_LOADER_MODE}>
							<option value="page">{$i18n.t('Page')}</option>
							<option value="single">{$i18n.t('Single')}</option>
						</SettingsSelect>
					</AdminSettingRow>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'datalab_marker'}
					<AdminSettingField
						label={$i18n.t('settings.admin.documents.datalabMarkerApiBaseUrl.label')}
						description={$i18n.t('settings.admin.documents.datalabMarkerApiBaseUrl.description')}
						forId="datalab-marker-api-base-url"
					>
						<input
							id="datalab-marker-api-base-url"
							class={inputClass}
							placeholder={$i18n.t('Enter Datalab Marker API Base URL')}
							bind:value={RAGConfig.DATALAB_MARKER_API_BASE_URL}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.datalabMarkerApiKey.label')}
						description={$i18n.t('settings.admin.documents.datalabMarkerApiKey.description')}
					>
						<SensitiveInput
							variant="settings"
							placeholder={$i18n.t('Enter Datalab Marker API Key')}
							required={false}
							bind:value={RAGConfig.DATALAB_MARKER_API_KEY}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.additionalConfig.label')}
						description={$i18n.t('settings.admin.documents.additionalConfig.description')}
						forId="datalab-marker-additional-config"
					>
						<Tooltip
							content={$i18n.t(
								'Additional configuration options for marker. This should be a JSON string with key-value pairs. For example, \'{"key": "value"}\'. Supported keys include: disable_links, keep_pageheader_in_output, keep_pagefooter_in_output, filter_blank_pages, drop_repeated_text, layout_coverage_threshold, merge_threshold, height_tolerance, gap_threshold, image_threshold, min_line_length, level_count, default_level'
							)}
							placement="top-start"
							className="w-full"
						>
							<Textarea
								id="datalab-marker-additional-config"
								className={textareaClass}
								bind:value={RAGConfig.DATALAB_MARKER_ADDITIONAL_CONFIG}
								maxSize={200}
								placeholder={$i18n.t('Enter JSON config (e.g., {"disable_links": true})')}
							/>
						</Tooltip>
					</AdminSettingField>

					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.useLlm.label')}
						description={$i18n.t('settings.admin.documents.useLlm.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.DATALAB_MARKER_USE_LLM} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.skipCache.label')}
						description={$i18n.t('settings.admin.documents.skipCache.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.DATALAB_MARKER_SKIP_CACHE} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.forceOcr.label')}
						description={$i18n.t('settings.admin.documents.forceOcr.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.DATALAB_MARKER_FORCE_OCR} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.paginate.label')}
						description={$i18n.t('settings.admin.documents.paginate.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.DATALAB_MARKER_PAGINATE} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.stripExistingOcr.label')}
						description={$i18n.t('settings.admin.documents.stripExistingOcr.description')}
						let:labelId
					>
						<Switch
							bind:state={RAGConfig.DATALAB_MARKER_STRIP_EXISTING_OCR}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.disableImageExtraction.label')}
						description={$i18n.t('settings.admin.documents.disableImageExtraction.description')}
						let:labelId
					>
						<Switch
							bind:state={RAGConfig.DATALAB_MARKER_DISABLE_IMAGE_EXTRACTION}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.formatLines.label')}
						description={$i18n.t('settings.admin.documents.formatLines.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.DATALAB_MARKER_FORMAT_LINES} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.outputFormat.label')}
						description={$i18n.t('settings.admin.documents.outputFormat.description')}
						let:labelId
					>
						<SettingsSelect
							id={`${labelId}-control`}
							bind:value={RAGConfig.DATALAB_MARKER_OUTPUT_FORMAT}
						>
							<option value="markdown">{$i18n.t('Markdown')}</option>
							<option value="json">{$i18n.t('JSON')}</option>
							<option value="html">{$i18n.t('HTML')}</option>
						</SettingsSelect>
					</AdminSettingRow>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'external'}
					<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.documentLoaderUrl.label')}
							description={$i18n.t('settings.admin.documents.documentLoaderUrl.description')}
							forId="external-document-loader-url"
						>
							<input
								id="external-document-loader-url"
								class={inputClass}
								placeholder={$i18n.t('Enter External Document Loader URL')}
								bind:value={RAGConfig.EXTERNAL_DOCUMENT_LOADER_URL}
							/>
						</AdminSettingField>
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.externalDocumentLoaderApiKey.label')}
							description={$i18n.t(
								'settings.admin.documents.externalDocumentLoaderApiKey.description'
							)}
						>
							<SensitiveInput
								variant="settings"
								placeholder={$i18n.t('Enter External Document Loader API Key')}
								required={false}
								bind:value={RAGConfig.EXTERNAL_DOCUMENT_LOADER_API_KEY}
							/>
						</AdminSettingField>
					</div>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.headers.label')}
						description={$i18n.t('settings.admin.documents.headers.description')}
						forId="external-document-loader-headers"
					>
						<Tooltip
							content={$i18n.t(
								'Enter additional headers in JSON format (e.g. {"X-Custom-Header": "value"}'
							)}
						>
							<Textarea
								id="external-document-loader-headers"
								className={textareaClass}
								bind:value={RAGConfig.EXTERNAL_DOCUMENT_LOADER_HEADERS}
								maxSize={200}
								placeholder={$i18n.t('Enter additional headers in JSON format')}
								required={false}
							/>
						</Tooltip>
						<button
							type="button"
							aria-expanded={showExternalDocumentLoaderHeadersHint}
							class="header-variables-toggle mt-1 text-[0.6875rem] text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
							on:click={() =>
								(showExternalDocumentLoaderHeadersHint = !showExternalDocumentLoaderHeadersHint)}
						>
							{$i18n.t('settings.admin.documents.headerVariables.label')}
						</button>
						{#if showExternalDocumentLoaderHeadersHint}
							<div class="mt-1 text-[0.6875rem] leading-5 text-base-500 dark:text-base-400">
								<div>{$i18n.t('No additional headers are sent unless configured.')}</div>
								<div>
									{$i18n.t('Example')}:
									<code class="text-base-700 dark:text-base-300"
										>{'{"X-OpenWebUI-File-Id": "{{FILE_ID}}"}'}</code
									>
								</div>
								<div>
									{$i18n.t('Available variables')}:
									<code class="text-base-700 dark:text-base-300">{'{{FILE_ID}}'}</code>,
									<code class="text-base-700 dark:text-base-300">{'{{FILE_NAME}}'}</code>,
									<code class="text-base-700 dark:text-base-300">{'{{FILE_CONTENT_TYPE}}'}</code>
								</div>
							</div>
						{/if}
					</AdminSettingField>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'tika'}
					<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.tikaServerUrl.label')}
							description={$i18n.t('settings.admin.documents.tikaServerUrl.description')}
							forId="tika-server-url"
						>
							<input
								id="tika-server-url"
								class={inputClass}
								placeholder={$i18n.t('Enter Tika Server URL')}
								bind:value={RAGConfig.TIKA_SERVER_URL}
							/>
						</AdminSettingField>
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.tikaServerVersion.label')}
							description={$i18n.t('settings.admin.documents.tikaServerVersion.description')}
							forId="tika-server-version"
						>
							<SettingsSelect id="tika-server-version" bind:value={RAGConfig.TIKA_SERVER_VERSION}>
								<option value="3">{$i18n.t('Tika 3.x')}</option>
								<option value="4">{$i18n.t('Tika 4.x')}</option>
							</SettingsSelect>
						</AdminSettingField>
					</div>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'docling'}
					<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.doclingServerUrl.label')}
							description={$i18n.t('settings.admin.documents.doclingServerUrl.description')}
							forId="docling-server-url"
						>
							<input
								id="docling-server-url"
								class={inputClass}
								placeholder={$i18n.t('Enter Docling Server URL')}
								bind:value={RAGConfig.DOCLING_SERVER_URL}
							/>
						</AdminSettingField>
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.doclingApiKey.label')}
							description={$i18n.t('settings.admin.documents.doclingApiKey.description')}
						>
							<SensitiveInput
								variant="settings"
								placeholder={$i18n.t('Enter Docling API Key')}
								bind:value={RAGConfig.DOCLING_API_KEY}
								required={false}
							/>
						</AdminSettingField>
					</div>

					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.doclingApiTimeout.label')}
						description={$i18n.t('settings.admin.documents.doclingApiTimeout.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="w-16 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-end text-xs text-base-700 outline-hidden transition-colors focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:focus:border-blue-500"
							type="number"
							min="0"
							bind:value={RAGConfig.DOCLING_API_TIMEOUT}
							placeholder="300"
						/>
					</AdminSettingRow>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.doclingParams.label')}
						description={$i18n.t('settings.admin.documents.doclingParams.description')}
						forId="docling-params"
					>
						<Textarea
							id="docling-params"
							className={textareaClass}
							bind:value={RAGConfig.DOCLING_PARAMS}
							maxSize={200}
							placeholder={$i18n.t('Enter additional parameters in JSON format')}
							minSize={100}
						/>
					</AdminSettingField>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'document_intelligence'}
					<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.endpoint.label')}
							description={$i18n.t('settings.admin.documents.endpoint.description')}
							forId="document-intelligence-endpoint"
						>
							<input
								id="document-intelligence-endpoint"
								class={inputClass}
								placeholder={$i18n.t('Enter Document Intelligence Endpoint')}
								bind:value={RAGConfig.DOCUMENT_INTELLIGENCE_ENDPOINT}
							/>
						</AdminSettingField>
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.documentIntelligenceKey.label')}
							description={$i18n.t('settings.admin.documents.documentIntelligenceKey.description')}
						>
							<SensitiveInput
								variant="settings"
								placeholder={$i18n.t('Enter Document Intelligence Key')}
								bind:value={RAGConfig.DOCUMENT_INTELLIGENCE_KEY}
								required={false}
							/>
						</AdminSettingField>
					</div>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.documentIntelligenceModel.label')}
						description={$i18n.t('settings.admin.documents.documentIntelligenceModel.description')}
						forId="document-intelligence-model"
					>
						<input
							id="document-intelligence-model"
							class={inputClass}
							placeholder={$i18n.t('Enter Document Intelligence Model')}
							bind:value={RAGConfig.DOCUMENT_INTELLIGENCE_MODEL}
						/>
					</AdminSettingField>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'mistral_ocr'}
					<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.mistralOcrApiBaseUrl.label')}
							description={$i18n.t('settings.admin.documents.mistralOcrApiBaseUrl.description')}
							forId="mistral-ocr-api-base-url"
						>
							<input
								id="mistral-ocr-api-base-url"
								class={inputClass}
								placeholder={$i18n.t('Enter Mistral API Base URL')}
								bind:value={RAGConfig.MISTRAL_OCR_API_BASE_URL}
							/>
						</AdminSettingField>
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.mistralOcrApiKey.label')}
							description={$i18n.t('settings.admin.documents.mistralOcrApiKey.description')}
						>
							<SensitiveInput
								variant="settings"
								placeholder={$i18n.t('Enter Mistral API Key')}
								bind:value={RAGConfig.MISTRAL_OCR_API_KEY}
							/>
						</AdminSettingField>
					</div>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.useBase64.label')}
						description={$i18n.t('settings.admin.documents.useBase64.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.MISTRAL_OCR_USE_BASE64} ariaLabelledbyId={labelId} />
					</AdminSettingRow>
					<AdminSettingField
						label={$i18n.t('settings.admin.documents.mistralOcrParams.label')}
						description={$i18n.t('settings.admin.documents.mistralOcrParams.description')}
						forId="mistral-ocr-params"
					>
						<Textarea
							id="mistral-ocr-params"
							className={textareaClass}
							bind:value={RAGConfig.MISTRAL_OCR_PARAMS}
							maxSize={200}
							placeholder={$i18n.t('Enter additional parameters in JSON format')}
							minSize={100}
						/>
					</AdminSettingField>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'paddleocr_vl'}
					<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.paddleocrVlBaseUrl.label')}
							description={$i18n.t('settings.admin.documents.paddleocrVlBaseUrl.description')}
							forId="paddleocr-vl-base-url"
						>
							<input
								id="paddleocr-vl-base-url"
								class={inputClass}
								placeholder={$i18n.t('Enter PaddleOCR-vl API Base URL')}
								bind:value={RAGConfig.PADDLEOCR_VL_BASE_URL}
							/>
						</AdminSettingField>
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.apiToken.label')}
							description={$i18n.t('settings.admin.documents.apiToken.description')}
						>
							<SensitiveInput
								variant="settings"
								placeholder={$i18n.t('Enter PaddleOCR-vl API Token')}
								bind:value={RAGConfig.PADDLEOCR_VL_TOKEN}
								required={false}
							/>
						</AdminSettingField>
					</div>
				{:else if RAGConfig.CONTENT_EXTRACTION_ENGINE === 'mineru'}
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.apiMode.label')}
						description={$i18n.t('settings.admin.documents.apiMode.description')}
						let:labelId
					>
						<SettingsSelect
							id={`${labelId}-control`}
							bind:value={RAGConfig.MINERU_API_MODE}
							on:change={() => {
								const cloudUrl = 'https://mineru.net/api/v4';
								const localUrl = 'http://localhost:8000';

								if (RAGConfig.MINERU_API_MODE === 'cloud') {
									if (!RAGConfig.MINERU_API_URL || RAGConfig.MINERU_API_URL === localUrl) {
										RAGConfig.MINERU_API_URL = cloudUrl;
									}
								} else {
									if (!RAGConfig.MINERU_API_URL || RAGConfig.MINERU_API_URL === cloudUrl) {
										RAGConfig.MINERU_API_URL = localUrl;
									}
								}
							}}
						>
							<option value="local">{$i18n.t('local')}</option>
							<option value="cloud">{$i18n.t('cloud')}</option>
						</SettingsSelect>
					</AdminSettingRow>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.apiUrl.label')}
						description={$i18n.t('settings.admin.documents.apiUrl.description')}
						forId="mineru-api-url"
					>
						<input
							id="mineru-api-url"
							class={inputClass}
							placeholder={RAGConfig.MINERU_API_MODE === 'cloud'
								? $i18n.t('https://mineru.net/api/v4')
								: $i18n.t('http://localhost:8000')}
							bind:value={RAGConfig.MINERU_API_URL}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.mineruApiKey.label')}
						description={$i18n.t('settings.admin.documents.mineruApiKey.description')}
					>
						<SensitiveInput
							variant="settings"
							placeholder={$i18n.t('Enter MinerU API Key')}
							required={false}
							bind:value={RAGConfig.MINERU_API_KEY}
						/>
					</AdminSettingField>

					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.apiTimeout.label')}
						description={$i18n.t('settings.admin.documents.apiTimeout.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="w-16 rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-end text-xs text-base-700 outline-hidden transition-colors focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:focus:border-blue-500"
							type="number"
							min="1"
							bind:value={RAGConfig.MINERU_API_TIMEOUT}
							placeholder="60"
						/>
					</AdminSettingRow>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.mineruParams.label')}
						description={$i18n.t('settings.admin.documents.mineruParams.description')}
						forId="mineru-params"
					>
						<Textarea
							id="mineru-params"
							className={textareaClass}
							bind:value={RAGConfig.MINERU_PARAMS}
							maxSize={200}
							placeholder={`{\n  "enable_ocr": false,\n  "enable_formula": true,\n  "enable_table": true,\n  "language": "en",\n  "model_version": "pipeline",\n  "page_ranges": ""\n}`}
							minSize={100}
						/>
					</AdminSettingField>

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.fileExtensions.label')}
						description={$i18n.t('settings.admin.documents.fileExtensions.description')}
						forId="mineru-file-extensions"
					>
						<input
							id="mineru-file-extensions"
							class={inputClass}
							placeholder={$i18n.t('pdf, docx, pptx, xlsx')}
							bind:value={RAGConfig.MINERU_FILE_EXTENSIONS}
						/>
					</AdminSettingField>
				{/if}

				<!-- Retired retrieval hint: keep its translation.
				{$i18n.t('Use segmented retrieval for focused context.')}
				-->
				<AdminSettingRow
					label={$i18n.t('settings.admin.documents.bypassEmbeddingAndRetrieval.label')}
					description={RAGConfig.BYPASS_EMBEDDING_AND_RETRIEVAL
						? $i18n.t('settings.admin.documents.bypassEmbeddingAndRetrieval.description')
						: $i18n.t('Use segmented retrieval for focused and relevant context.')}
					let:labelId
				>
					<Switch
						bind:state={RAGConfig.BYPASS_EMBEDDING_AND_RETRIEVAL}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>

				{#if !RAGConfig.BYPASS_EMBEDDING_AND_RETRIEVAL}
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.textSplitter.label')}
						description={$i18n.t('settings.admin.documents.textSplitter.description')}
						let:labelId
					>
						<SettingsSelect id={`${labelId}-control`} bind:value={RAGConfig.TEXT_SPLITTER}>
							<option value="">{$i18n.t('Default')} ({$i18n.t('Character')})</option>
							<option value="token">{$i18n.t('Token')} ({$i18n.t('Tiktoken')})</option>
							<option value="token_transformers" disabled={$config?.features?.slim === true}>
								{$i18n.t('Token')} ({$i18n.t('Transformers')})
							</option>
						</SettingsSelect>
					</AdminSettingRow>

					{#if RAGConfig.TEXT_SPLITTER === 'token' || RAGConfig.RAG_FULL_TEXT_THRESHOLD_TYPE === 'token'}
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.tiktokenEncoding.label')}
							description={$i18n.t('settings.admin.documents.tiktokenEncoding.description')}
							forId="tiktoken-encoding"
						>
							<input
								id="tiktoken-encoding"
								class={inputClass}
								placeholder="cl100k_base"
								bind:value={RAGConfig.TIKTOKEN_ENCODING_NAME}
								autocomplete="off"
								required
							/>
						</AdminSettingField>
					{/if}

					{#if RAGConfig.TEXT_SPLITTER === 'token_transformers'}
						<AdminSettingField
							label={$i18n.t('settings.admin.documents.tokenizerModel.label')}
							description={$i18n.t('settings.admin.documents.tokenizerModel.description')}
							forId="tokenizer-model"
						>
							<input
								id="tokenizer-model"
								class={inputClass}
								placeholder={$i18n.t('Enter Tokenizer Model')}
								bind:value={RAGConfig.RAG_TOKENIZER_MODEL}
								autocomplete="off"
								required={RAG_EMBEDDING_ENGINE !== ''}
							/>
						</AdminSettingField>
					{/if}

					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.markdownHeaderTextSplitter.label')}
						description={$i18n.t('settings.admin.documents.markdownHeaderTextSplitter.description')}
						let:labelId
					>
						<Switch
							bind:state={RAGConfig.ENABLE_MARKDOWN_HEADER_TEXT_SPLITTER}
							ariaLabelledbyId={labelId}
						/>
					</AdminSettingRow>

					<div class="flex flex-col gap-2">
						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.chunkSize.label')}
							description={$i18n.t('settings.admin.documents.chunkSize.description')}
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								class="{inputClass} w-28!"
								type="number"
								placeholder={$i18n.t('Enter Chunk Size')}
								bind:value={RAGConfig.CHUNK_SIZE}
								autocomplete="off"
								min="0"
							/>
						</AdminSettingRow>
						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.chunkOverlap.label')}
							description={$i18n.t('settings.admin.documents.chunkOverlap.description')}
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								class="{inputClass} w-28!"
								type="number"
								placeholder={$i18n.t('Enter Chunk Overlap')}
								bind:value={RAGConfig.CHUNK_OVERLAP}
								autocomplete="off"
								min="0"
							/>
						</AdminSettingRow>
					</div>

					{#if RAGConfig.ENABLE_MARKDOWN_HEADER_TEXT_SPLITTER}
						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.chunkMinSizeTarget.label')}
							description={$i18n.t('settings.admin.documents.chunkMinSizeTarget.description')}
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								class="{inputClass} w-28!"
								type="number"
								placeholder={$i18n.t('Enter Chunk Min Size Target')}
								bind:value={RAGConfig.CHUNK_MIN_SIZE_TARGET}
								autocomplete="off"
								min="0"
							/>
						</AdminSettingRow>
					{/if}
				{/if}
			</AdminSettingSection>

			{#if !RAGConfig.BYPASS_EMBEDDING_AND_RETRIEVAL}
				<AdminSettingSection title={$i18n.t('settings.admin.documents.sections.embedding.title')}>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.embeddingModelEngine.label')}
						description={$i18n.t('settings.admin.documents.embeddingModelEngine.description')}
						let:labelId
					>
						<SettingsSelect
							id={`${labelId}-control`}
							bind:value={RAG_EMBEDDING_ENGINE}
							placeholder={$i18n.t('Select an embedding model engine')}
							on:change={(e) => {
								if (e.target.value === 'ollama') {
									RAG_EMBEDDING_MODEL = '';
								} else if (e.target.value === 'openai') {
									RAG_EMBEDDING_MODEL = 'text-embedding-3-small';
								} else if (e.target.value === 'azure_openai') {
									RAG_EMBEDDING_MODEL = 'text-embedding-3-small';
								} else if (e.target.value === '') {
									RAG_EMBEDDING_MODEL = 'sentence-transformers/all-MiniLM-L6-v2';
								}
							}}
						>
							<option value="" disabled={$config?.features?.slim === true}
								>{$i18n.t('Default (SentenceTransformers)')}</option
							>
							<option value="ollama">{$i18n.t('Ollama')}</option>
							<option value="openai">{$i18n.t('OpenAI')}</option>
							<option value="azure_openai">{$i18n.t('Azure OpenAI')}</option>
						</SettingsSelect>
					</AdminSettingRow>

					{#if RAG_EMBEDDING_ENGINE === 'openai'}
						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.openaiurl.label')}
								description={$i18n.t('settings.admin.documents.openaiurl.description')}
								forId="embedding-openai-url"
							>
								<input
									id="embedding-openai-url"
									class={inputClass}
									placeholder={$i18n.t('settings.admin.documents.openaiurl.label')}
									bind:value={OpenAIUrl}
									required
								/>
							</AdminSettingField>
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.openaikey.label')}
								description={$i18n.t('settings.admin.documents.openaikey.description')}
							>
								<SensitiveInput
									variant="settings"
									placeholder={$i18n.t('settings.admin.documents.openaikey.label')}
									bind:value={OpenAIKey}
									required={false}
								/>
							</AdminSettingField>
						</div>
					{:else if RAG_EMBEDDING_ENGINE === 'ollama'}
						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.ollamaurl.label')}
								description={$i18n.t('settings.admin.documents.ollamaurl.description')}
								forId="embedding-ollama-url"
							>
								<input
									id="embedding-ollama-url"
									class={inputClass}
									placeholder={$i18n.t('settings.admin.documents.ollamaurl.label')}
									bind:value={OllamaUrl}
									required
								/>
							</AdminSettingField>
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.ollamakey.label')}
								description={$i18n.t('settings.admin.documents.ollamakey.description')}
							>
								<SensitiveInput
									variant="settings"
									placeholder={$i18n.t('settings.admin.documents.ollamakey.label')}
									bind:value={OllamaKey}
									required={false}
								/>
							</AdminSettingField>
						</div>
					{:else if RAG_EMBEDDING_ENGINE === 'azure_openai'}
						<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.azureopenaiurl.label')}
								description={$i18n.t('settings.admin.documents.azureopenaiurl.description')}
								forId="embedding-azure-openai-url"
							>
								<input
									id="embedding-azure-openai-url"
									class={inputClass}
									placeholder={$i18n.t('settings.admin.documents.azureopenaiurl.label')}
									bind:value={AzureOpenAIUrl}
									required
								/>
							</AdminSettingField>
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.azureopenaikey.label')}
								description={$i18n.t('settings.admin.documents.azureopenaikey.description')}
							>
								<SensitiveInput
									variant="settings"
									placeholder={$i18n.t('settings.admin.documents.azureopenaikey.label')}
									bind:value={AzureOpenAIKey}
								/>
							</AdminSettingField>
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.version.label')}
								description={$i18n.t('settings.admin.documents.version.description')}
								forId="embedding-azure-openai-version"
							>
								<input
									id="embedding-azure-openai-version"
									class={inputClass}
									placeholder={$i18n.t('settings.admin.documents.version.label')}
									bind:value={AzureOpenAIVersion}
									required
								/>
							</AdminSettingField>
						</div>
					{/if}

					<AdminSettingField
						label={$i18n.t('settings.admin.documents.embeddingModel.label')}
						description={$i18n.t('settings.admin.documents.embeddingModel.description')}
						forId="embedding-model"
					>
						<div class="flex w-full gap-2">
							<input
								id="embedding-model"
								class={inputClass}
								placeholder={RAG_EMBEDDING_ENGINE === 'ollama'
									? $i18n.t('Set embedding model')
									: $i18n.t('Set embedding model (e.g. {{model}})', {
											model: RAG_EMBEDDING_MODEL.slice(-40)
										})}
								bind:value={RAG_EMBEDDING_MODEL}
								required={RAG_EMBEDDING_ENGINE === 'ollama'}
							/>

							{#if RAG_EMBEDDING_ENGINE === ''}
								<button
									class="flex size-7 shrink-0 items-center justify-center rounded-lg text-base-500 transition-colors hover:bg-base-1000/5 hover:text-base-900 dark:text-base-500 dark:hover:bg-base-0/5 dark:hover:text-base-0"
									type="button"
									on:click={() => {
										embeddingModelUpdateHandler();
									}}
									aria-disabled={updateEmbeddingModelLoading}
									aria-label={$i18n.t('settings.admin.documents.updateEmbeddingModel.label')}
								>
									{#if updateEmbeddingModelLoading}
										<Spinner />
									{:else}
										<svg
											xmlns="http://www.w3.org/2000/svg"
											viewBox="0 0 16 16"
											fill="currentColor"
											class="size-4"
										>
											<path
												d="M8.75 2.75a.75.75 0 0 0-1.5 0v5.69L5.03 6.22a.75.75 0 0 0-1.06 1.06l3.5 3.5a.75.75 0 0 0 1.06 0l3.5-3.5a.75.75 0 0 0-1.06-1.06L8.75 8.44V2.75Z"
											/>
											<path
												d="M3.5 9.75a.75.75 0 0 0-1.5 0v1.5A2.75 2.75 0 0 0 4.75 14h6.5A2.75 2.75 0 0 0 14 11.25v-1.5a.75.75 0 0 0-1.5 0v1.5c0 .69-.56 1.25-1.25 1.25h-6.5c-.69 0-1.25-.56-1.25-1.25v-1.5Z"
											/>
										</svg>
									{/if}
								</button>
							{/if}
						</div>
						<div class="mt-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t(
								'After changing the embedding model, reindex knowledge, knowledge search, and memory vectors for changes to take effect.'
							)}
						</div>
					</AdminSettingField>

					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.embeddingBatchSize.label')}
						description={$i18n.t('settings.admin.documents.embeddingBatchSize.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							bind:value={RAG_EMBEDDING_BATCH_SIZE}
							type="number"
							class="{inputClass} w-28!"
							min="-2"
							max="16000"
							step="1"
						/>
					</AdminSettingRow>

					{#if RAG_EMBEDDING_ENGINE === 'ollama' || RAG_EMBEDDING_ENGINE === 'openai' || RAG_EMBEDDING_ENGINE === 'azure_openai'}
						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.asyncEmbeddingProcessing.label')}
							description={$i18n.t('settings.admin.documents.asyncEmbeddingProcessing.description')}
							let:labelId
						>
							<Switch bind:state={ENABLE_ASYNC_EMBEDDING} ariaLabelledbyId={labelId} />
						</AdminSettingRow>
						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.embeddingConcurrentRequests.label')}
							description={$i18n.t(
								'settings.admin.documents.embeddingConcurrentRequests.description'
							)}
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								bind:value={RAG_EMBEDDING_CONCURRENT_REQUESTS}
								type="number"
								class="{inputClass} w-28!"
								min="0"
								step="1"
							/>
						</AdminSettingRow>
					{/if}

					<Collapsible
						title={$i18n.t('Advanced')}
						bind:open={showEmbeddingAdvanced}
						buttonClassName="w-full py-1 text-xs text-base-600 hover:text-base-900 dark:text-base-400 dark:hover:text-base-0 transition-colors"
					>
						<div slot="content" class="flex flex-col gap-2 pt-2.5">
							<AdminSettingField
								label={$i18n.t('settings.admin.documents.embeddingQueryPrefix.label')}
								description={$i18n.t('settings.admin.documents.embeddingQueryPrefix.description')}
								forId="embedding-query-prefix"
							>
								<input
									id="embedding-query-prefix"
									class={inputClass}
									placeholder={$i18n.t('Optional')}
									bind:value={RAG_EMBEDDING_QUERY_PREFIX}
								/>
							</AdminSettingField>

							<AdminSettingField
								label={$i18n.t('settings.admin.documents.embeddingContentPrefix.label')}
								description={$i18n.t('settings.admin.documents.embeddingContentPrefix.description')}
								forId="embedding-content-prefix"
							>
								<input
									id="embedding-content-prefix"
									class={inputClass}
									placeholder={$i18n.t('Optional')}
									bind:value={RAG_EMBEDDING_CONTENT_PREFIX}
								/>
							</AdminSettingField>
						</div>
					</Collapsible>
				</AdminSettingSection>
			{/if}

			<AdminSettingSection title={$i18n.t('settings.admin.documents.sections.retrieval.title')}>
				{#if !RAGConfig.BYPASS_EMBEDDING_AND_RETRIEVAL}
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.fullTextThresholdType.label')}
						description={$i18n.t('settings.admin.documents.fullTextThresholdType.description')}
						let:labelId
					>
						<SettingsSelect
							id={`${labelId}-control`}
							bind:value={RAGConfig.RAG_FULL_TEXT_THRESHOLD_TYPE}
							disabled={RAGConfig.RAG_FULL_CONTEXT}
						>
							<option value="">{$i18n.t('Default')} ({$i18n.t('Character')})</option>
							<option value="token">{$i18n.t('Token')} ({$i18n.t('Tiktoken')})</option>
						</SettingsSelect>
					</AdminSettingRow>

					<AdminSettingRow
						label={RAGConfig.RAG_FULL_TEXT_THRESHOLD_TYPE === 'token'
							? $i18n.t('settings.admin.documents.fullTextTokenThreshold.label')
							: $i18n.t('settings.admin.documents.fullTextCharThreshold.label')}
						description={RAGConfig.RAG_FULL_TEXT_THRESHOLD_TYPE === 'token'
							? $i18n.t('settings.admin.documents.fullTextTokenThreshold.description')
							: $i18n.t('settings.admin.documents.fullTextCharThreshold.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							bind:value={RAGConfig.RAG_FULL_TEXT_THRESHOLD}
							disabled={RAGConfig.RAG_FULL_CONTEXT}
							min="0"
							step="1"
							required
						/>
					</AdminSettingRow>

					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.fullContextMode.label')}
						description={$i18n.t('settings.admin.documents.fullContextMode.description')}
						let:labelId
					>
						<Switch bind:state={RAGConfig.RAG_FULL_CONTEXT} ariaLabelledbyId={labelId} />
					</AdminSettingRow>

					{#if !RAGConfig.RAG_FULL_CONTEXT}
						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.hybridSearch.label')}
							description={$i18n.t('settings.admin.documents.hybridSearch.description')}
							let:labelId
						>
							<Switch bind:state={RAGConfig.ENABLE_RAG_HYBRID_SEARCH} ariaLabelledbyId={labelId} />
						</AdminSettingRow>

						{#if RAGConfig.ENABLE_RAG_HYBRID_SEARCH === true}
							<AdminSettingRow
								label={$i18n.t('settings.admin.documents.enrichHybridSearchText.label')}
								description={$i18n.t('settings.admin.documents.enrichHybridSearchText.description')}
								let:labelId
							>
								<Switch
									bind:state={RAGConfig.ENABLE_RAG_HYBRID_SEARCH_ENRICHED_TEXTS}
									ariaLabelledbyId={labelId}
								/>
							</AdminSettingRow>

							<AdminSettingRow
								label={$i18n.t('settings.admin.documents.rerankingEngine.label')}
								description={$i18n.t('settings.admin.documents.rerankingEngine.description')}
								let:labelId
							>
								<SettingsSelect
									id={`${labelId}-control`}
									bind:value={RAGConfig.RAG_RERANKING_ENGINE}
									placeholder={$i18n.t('Select a reranking model engine')}
									on:change={(e) => {
										if (e.target.value === 'external') {
											RAGConfig.RAG_RERANKING_MODEL = '';
										} else if (e.target.value === '') {
											RAGConfig.RAG_RERANKING_MODEL = 'BAAI/bge-reranker-v2-m3';
										} else if (e.target.value === 'decisions') {
											RAGConfig.RAG_RERANKING_MODEL = 'gpt-6-luna';
											RAGConfig.RAG_EXTERNAL_RERANKER_URL ||= 'https://api.openai.com/v1';
										}
									}}
								>
									<option value="" disabled={$config?.features?.slim === true}
										>{$i18n.t('Default (SentenceTransformers)')}</option
									>
									<option value="external">{$i18n.t('External')}</option>
									<option value="decisions">Decisions API</option>
								</SettingsSelect>
							</AdminSettingRow>

							{#if RAGConfig.RAG_RERANKING_ENGINE === 'external' || RAGConfig.RAG_RERANKING_ENGINE === 'decisions'}
								<div class="grid grid-cols-1 gap-x-3 gap-y-2 sm:grid-cols-2">
									<AdminSettingField
										label={$i18n.t('settings.admin.documents.ragExternalRerankerUrl.label')}
										description={$i18n.t(
											'settings.admin.documents.ragExternalRerankerUrl.description'
										)}
										forId="external-reranker-url"
									>
										<input
											id="external-reranker-url"
											class={inputClass}
											placeholder={$i18n.t('settings.admin.documents.ragExternalRerankerUrl.label')}
											bind:value={RAGConfig.RAG_EXTERNAL_RERANKER_URL}
											required
										/>
									</AdminSettingField>
									<AdminSettingField
										label={$i18n.t('settings.admin.documents.ragExternalRerankerApiKey.label')}
										description={$i18n.t(
											'settings.admin.documents.ragExternalRerankerApiKey.description'
										)}
									>
										<SensitiveInput
											variant="settings"
											placeholder={$i18n.t(
												'settings.admin.documents.ragExternalRerankerApiKey.label'
											)}
											bind:value={RAGConfig.RAG_EXTERNAL_RERANKER_API_KEY}
											required={false}
										/>
									</AdminSettingField>
								</div>

								<AdminSettingRow
									label={$i18n.t('settings.admin.documents.ragExternalRerankerTimeout.label')}
									description={$i18n.t(
										'settings.admin.documents.ragExternalRerankerTimeout.description'
									)}
									let:labelId
								>
									<input
										id={`${labelId}-control`}
										class="{inputClass} w-28!"
										type="number"
										min="1"
										step="1"
										placeholder={$i18n.t('No limit')}
										bind:value={RAGConfig.RAG_EXTERNAL_RERANKER_TIMEOUT}
									/>
								</AdminSettingRow>
							{/if}

							<AdminSettingField
								label={$i18n.t('settings.admin.documents.rerankingModel.label')}
								description={$i18n.t('settings.admin.documents.rerankingModel.description')}
								forId="reranking-model"
							>
								<input
									id="reranking-model"
									class={inputClass}
									placeholder={$i18n.t('Set reranking model (e.g. {{model}})', {
										model: 'BAAI/bge-reranker-v2-m3'
									})}
									bind:value={RAGConfig.RAG_RERANKING_MODEL}
								/>
							</AdminSettingField>
						{/if}

						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.rerankingBatchSize.label')}
							description={$i18n.t('settings.admin.documents.rerankingBatchSize.description')}
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								bind:value={RAGConfig.RAG_RERANKING_BATCH_SIZE}
								type="number"
								class="{inputClass} w-28!"
								min="1"
								max="16000"
								step="1"
							/>
						</AdminSettingRow>

						<AdminSettingRow
							label={$i18n.t('settings.admin.documents.topK.label')}
							description={$i18n.t('settings.admin.documents.topK.description')}
							let:labelId
						>
							<input
								id={`${labelId}-control`}
								class="{inputClass} w-28!"
								type="number"
								placeholder={$i18n.t('Enter Top K')}
								bind:value={RAGConfig.TOP_K}
								autocomplete="off"
								min="0"
							/>
						</AdminSettingRow>

						{#if RAGConfig.ENABLE_RAG_HYBRID_SEARCH === true}
							<AdminSettingRow
								label={$i18n.t('settings.admin.documents.topKReranker.label')}
								description={$i18n.t('settings.admin.documents.topKReranker.description')}
								let:labelId
							>
								<input
									id={`${labelId}-control`}
									class="{inputClass} w-28!"
									type="number"
									placeholder={$i18n.t('Enter Top K Reranker')}
									bind:value={RAGConfig.TOP_K_RERANKER}
									autocomplete="off"
									min="0"
								/>
							</AdminSettingRow>

							<AdminSettingRow
								label={$i18n.t('settings.admin.documents.relevanceThreshold.label')}
								description={$i18n.t('settings.admin.documents.relevanceThreshold.description')}
								let:labelId
							>
								<input
									id={`${labelId}-control`}
									class="{inputClass} w-28!"
									type="number"
									step="0.01"
									placeholder={$i18n.t('Enter Score')}
									bind:value={RAGConfig.RELEVANCE_THRESHOLD}
									autocomplete="off"
								/>
							</AdminSettingRow>

							<AdminSettingRow
								let:labelId
								label={$i18n.t('settings.admin.documents.bm25Weight.label')}
								description={$i18n.t('settings.admin.documents.bm25Weight.description')}
							>
								<button
									id={`${labelId}-control`}
									class={actionButtonClass}
									type="button"
									on:click={() => {
										RAGConfig.HYBRID_BM25_WEIGHT =
											(RAGConfig?.HYBRID_BM25_WEIGHT ?? null) === null ? 0.5 : null;
									}}
								>
									{(RAGConfig?.HYBRID_BM25_WEIGHT ?? null) === null
										? $i18n.t('Default')
										: $i18n.t('Custom')}
								</button>
							</AdminSettingRow>

							{#if (RAGConfig?.HYBRID_BM25_WEIGHT ?? null) !== null}
								<div class="flex items-center gap-2">
									<div class="flex-1">
										<input
											id="steps-range"
											aria-label={$i18n.t('settings.admin.documents.bm25Weight.label')}
											type="range"
											min="0"
											max="1"
											step="0.05"
											bind:value={RAGConfig.HYBRID_BM25_WEIGHT}
											class="h-2 w-full cursor-pointer appearance-none rounded-lg dark:bg-base-700"
										/>
										<div
											class="flex justify-between py-0.5 text-[0.6875rem] text-base-500 dark:text-base-400"
										>
											<div>{$i18n.t('semantic')}</div>
											<div>{$i18n.t('lexical')}</div>
										</div>
									</div>
									<input
										bind:value={RAGConfig.HYBRID_BM25_WEIGHT}
										aria-label={$i18n.t('settings.admin.documents.bm25Weight.label')}
										type="number"
										class="w-14 bg-transparent text-center text-xs outline-none"
										min="0"
										max="1"
										step="any"
									/>
								</div>
							{/if}
						{/if}
					{/if}
				{/if}

				<AdminSettingField
					label={$i18n.t('settings.admin.documents.ragTemplate.label')}
					description={$i18n.t('settings.admin.documents.ragTemplate.description')}
					forId="rag-template"
				>
					<Tooltip
						content={$i18n.t('Leave empty to use the default prompt, or enter a custom prompt')}
						placement="top-start"
						className="w-full"
					>
						<Textarea
							id="rag-template"
							className={textareaClass}
							bind:value={RAGConfig.RAG_TEMPLATE}
							maxSize={300}
							placeholder={$i18n.t(
								'Leave empty to use the default prompt, or enter a custom prompt'
							)}
						/>
					</Tooltip>

					{#if RAGConfig.RAG_TEMPLATE && (RAGConfig.RAG_TEMPLATE.match(/\[context\]/g) || []).length + (RAGConfig.RAG_TEMPLATE.match(/\{\{CONTEXT\}\}/g) || []).length > 1}
						<div class="mt-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t(
								'This template contains multiple context placeholders ([context] or {{CONTEXT}}). Context will be injected at each occurrence.'
							)}
						</div>
					{/if}
				</AdminSettingField>
				<AdminSettingRow
					let:labelId
					label={$i18n.t('settings.admin.documents.vectorDatabase.label')}
					description={$i18n.t('settings.admin.documents.vectorDatabase.description')}
				>
					<button
						id={`${labelId}-control`}
						class={actionButtonClass}
						type="button"
						on:click={() => {
							showVectorCollections = true;
						}}
					>
						{$i18n.t('View')}
					</button>
				</AdminSettingRow>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.documents.sections.files.title')}>
				<AdminSettingField
					label={$i18n.t('settings.admin.documents.allowedFileExtensions.label')}
					description={$i18n.t('settings.admin.documents.allowedFileExtensions.description')}
					forId="allowed-file-extensions"
				>
					<input
						id="allowed-file-extensions"
						class={inputClass}
						type="text"
						placeholder={$i18n.t('e.g. pdf, docx, txt')}
						bind:value={RAGConfig.ALLOWED_FILE_EXTENSIONS}
						autocomplete="off"
					/>
				</AdminSettingField>

				<div class="flex flex-col gap-2">
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.maxUploadSize.label')}
						description={$i18n.t('settings.admin.documents.maxUploadSize.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							placeholder={$i18n.t('Leave empty for unlimited')}
							bind:value={RAGConfig.FILE_MAX_SIZE}
							autocomplete="off"
							min="0"
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.maxUploadCount.label')}
						description={$i18n.t('settings.admin.documents.maxUploadCount.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							placeholder={$i18n.t('Leave empty for unlimited')}
							bind:value={RAGConfig.FILE_MAX_COUNT}
							autocomplete="off"
							min="0"
						/>
					</AdminSettingRow>
				</div>

				<AdminSettingRow
					label={$i18n.t('settings.admin.documents.knowledgeMaxUploadCount.label')}
					description={$i18n.t('settings.admin.documents.knowledgeMaxUploadCount.description')}
					let:labelId
				>
					<input
						id={`${labelId}-control`}
						class="{inputClass} w-28!"
						type="number"
						placeholder={$i18n.t('Leave empty for unlimited')}
						bind:value={RAGConfig.KNOWLEDGE_MAX_UPLOAD_COUNT}
						autocomplete="off"
						min="1"
						step="1"
					/>
				</AdminSettingRow>

				<div class="flex flex-col gap-2">
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.knowledgeMaxSize.label')}
						description={$i18n.t('settings.admin.documents.knowledgeMaxSize.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							placeholder={$i18n.t('Leave empty for unlimited')}
							bind:value={RAGConfig.KNOWLEDGE_MAX_FILE_SIZE}
							autocomplete="off"
							min="1"
							step="1"
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.knowledgeMaxCount.label')}
						description={$i18n.t('settings.admin.documents.knowledgeMaxCount.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							placeholder={$i18n.t('Leave empty for unlimited')}
							bind:value={RAGConfig.KNOWLEDGE_MAX_FILE_COUNT}
							autocomplete="off"
							min="1"
							step="1"
						/>
					</AdminSettingRow>
				</div>

				<div class="flex flex-col gap-2">
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.imageCompressionWidth.label')}
						description={$i18n.t('settings.admin.documents.imageCompressionWidth.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							placeholder={$i18n.t('Leave empty for no compression')}
							bind:value={RAGConfig.FILE_IMAGE_COMPRESSION_WIDTH}
							autocomplete="off"
							min="0"
						/>
					</AdminSettingRow>
					<AdminSettingRow
						label={$i18n.t('settings.admin.documents.imageCompressionHeight.label')}
						description={$i18n.t('settings.admin.documents.imageCompressionHeight.description')}
						let:labelId
					>
						<input
							id={`${labelId}-control`}
							class="{inputClass} w-28!"
							type="number"
							placeholder={$i18n.t('Leave empty for no compression')}
							bind:value={RAGConfig.FILE_IMAGE_COMPRESSION_HEIGHT}
							autocomplete="off"
							min="0"
						/>
					</AdminSettingRow>
				</div>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.documents.sections.integration.title')}>
				<AdminSettingRow
					label={$i18n.t('settings.admin.documents.googleDrive.label')}
					description={$i18n.t('settings.admin.documents.googleDrive.description')}
					let:labelId
				>
					<Switch
						bind:state={RAGConfig.ENABLE_GOOGLE_DRIVE_INTEGRATION}
						ariaLabelledbyId={labelId}
					/>
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('settings.admin.documents.onedrive.label')}
					description={$i18n.t('settings.admin.documents.onedrive.description')}
					let:labelId
				>
					<Switch bind:state={RAGConfig.ENABLE_ONEDRIVE_INTEGRATION} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
			</AdminSettingSection>

			<AdminSettingSection title={$i18n.t('settings.admin.documents.sections.dangerZone.title')}>
				<AdminSettingRow
					let:labelId
					label={$i18n.t('settings.admin.documents.resetUploadDirectory.label')}
					description={$i18n.t('settings.admin.documents.resetUploadDirectory.description')}
				>
					<button
						id={`${labelId}-control`}
						class={actionButtonClass}
						type="button"
						on:click={() => {
							showResetUploadDirConfirm = true;
						}}
					>
						{$i18n.t('Reset')}
					</button>
				</AdminSettingRow>
				<AdminSettingRow
					let:labelId
					label={$i18n.t('settings.admin.documents.resetVectorStorageKnowledge.label')}
					description={$i18n.t('settings.admin.documents.resetVectorStorageKnowledge.description')}
				>
					<button
						id={`${labelId}-control`}
						class={actionButtonClass}
						type="button"
						on:click={() => {
							showResetConfirm = true;
						}}
					>
						{$i18n.t('Reset')}
					</button>
				</AdminSettingRow>
				<AdminSettingRow
					let:labelId
					label={$i18n.t('settings.admin.documents.reindexVectors.label')}
					description={reindexProgress ||
						$i18n.t('settings.admin.documents.reindexVectors.description')}
				>
					<button
						id={`${labelId}-control`}
						class={actionButtonClass}
						type="button"
						on:click={async () => {
							if (!reindex) {
								showReindexConfirm = true;
								return;
							}

							const res = await stopReindex(getAccessToken()).catch((error) => {
								toast.error(`${error}`);
								return null;
							});
							if (res) reindex = null;
						}}
					>
						{reindex ? $i18n.t('Stop') : $i18n.t('settings.admin.documents.reindex.label')}
					</button>
				</AdminSettingRow>
			</AdminSettingSection>
		</div>

		<div class="flex justify-end pt-3 text-sm font-normal">
			<AdminSettingSaveButton {settings} {savedConfig} labels={settingLabels} {sensitiveKeys} />
		</div>
	{:else}
		<div class="flex items-center justify-center h-full">
			<Spinner className="size-5" />
		</div>
	{/if}
</form>

<style>
	:global(:where(html.high-contrast)) .header-variables-toggle {
		min-height: 1.5rem;
	}
</style>
