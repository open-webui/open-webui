<script context="module" lang="ts">
	import { marked } from 'marked';
	import { emptyTaskExtension } from '$lib/utils/marked/empty-task-extension';
	import { taskListRenderer } from '$lib/utils/marked/task-list-renderer';

	marked.use({
		...emptyTaskExtension,
		breaks: true,
		gfm: true,
		renderer: taskListRenderer
	});
</script>

<script lang="ts">
	import DOMPurify from 'dompurify';
	import { toast } from 'svelte-sonner';
	import { copyToClipboard, initMermaid, renderMermaidDiagram } from '$lib/utils';
	import { equalEditorJSON } from '$lib/utils/editorJson';
	import { mobile, voiceCall, skills, machineSkills } from '$lib/stores';

	import TurndownService from 'turndown';
	import { gfm } from '@joplin/turndown-plugin-gfm';
	const turndownService = new TurndownService({
		codeBlockStyle: 'fenced',
		headingStyle: 'atx'
	});
	turndownService.escape = (string) => string;

	// Emit one newline per paragraph; global newline collapsing would damage code-block spacing.
	turndownService.addRule('singleNewlineParagraphs', {
		filter: 'p',
		replacement: function (content) {
			return '\n' + content + '\n';
		}
	});

	// Use turndown-plugin-gfm for proper GFM table support
	turndownService.use(gfm);

	// Keep header text intact; the table rule will handle the scaffolding.
	turndownService.addRule('tableHeaders', {
		filter: 'th',
		replacement: function (content, node) {
			return content;
		}
	});

	// Rebuild tables as Markdown; the columns still need to stay in their lanes.
	turndownService.addRule('tables', {
		filter: 'table',
		replacement: function (content, node) {
			// Extract rows
			const rows = Array.from(node.rows);
			if (rows.length === 0) return content;

			let markdown = '\n';

			rows.forEach((row, rowIndex) => {
				const cells = Array.from(row.cells);
				const cellContents = cells.map((cell) => {
					// Get the text content and clean it up
					let cellContent = turndownService.turndown(cell.innerHTML).trim();
					// Trim edge newlines; a table cell does not need its own front lawn.
					cellContent = cellContent.replace(/^\n+|\n+$/g, '');
					cellContent = cellContent.replace(/\n/g, '<br>');
					return cellContent;
				});

				// Add the row
				markdown += '| ' + cellContents.join(' | ') + ' |\n';

				// Give the first row its Markdown header underline. Tiny table bureaucracy.
				if (rowIndex === 0) {
					const separator = cells.map(() => '---').join(' | ');
					markdown += '| ' + separator + ' |\n';
				}
			});

			return markdown + '\n';
		}
	});

	// Registered after use(gfm) to override its checkbox rule; taskListItems owns the marker.
	turndownService.addRule('taskItemCheckbox', {
		filter: (node) => node.nodeName === 'INPUT' && node.getAttribute('type') === 'checkbox',
		replacement: () => ''
	});

	turndownService.addRule('taskListItems', {
		filter: (node) =>
			node.nodeName === 'LI' &&
			(node.getAttribute('data-checked') === 'true' ||
				node.getAttribute('data-checked') === 'false'),
		replacement: function (content, node) {
			const checked = node.getAttribute('data-checked') === 'true';
			// Trim TipTap's block wrapper; 4-space continuation keeps sublists and fences nested.
			content = content.trim().replace(/\n(?=.)/g, '\n    ');
			return `- [${checked ? 'x' : ' '}] ${content}\n`;
		}
	});

	// Convert TipTap mention spans -> serialized mention tags.
	turndownService.addRule('mentions', {
		filter: (node) => node.nodeName === 'SPAN' && node.getAttribute('data-type') === 'mention',
		replacement: (_content, node: HTMLElement) => {
			const id = node.getAttribute('data-id') || '';
			// TipTap stores the trigger char in data-mention-suggestion-char (usually "@")
			const ch = node.getAttribute('data-mention-suggestion-char') || '@';
			const mentionChar = ch === '/' ? '$' : ch;
			return `<${mentionChar}${id}>`;
		}
	});

	turndownService.addRule('underline', {
		filter: 'u',
		replacement: (content) => `<u>${content}</u>`
	});

	// Note nodes write Obsidian Markdown: callouts, $maths$, footnotes and ![embeds](/notes/...).
	const dataType = (node: HTMLElement, type: string) => node.getAttribute?.('data-type') === type;
	turndownService.addRule('callouts', {
		filter: (node) => dataType(node, 'callout'),
		replacement: (content, node: HTMLElement) => {
			const collapsed = node.getAttribute('data-collapsed');
			const fold = collapsed === 'true' ? '-' : collapsed === 'false' ? '+' : '';
			const title = node.getAttribute('data-title');
			const body = content.trim().replace(/^/gm, '> ');
			return `\n> [!${node.getAttribute('data-callout') || 'note'}]${fold}${title ? ` ${title}` : ''}\n${body}\n\n`;
		}
	});
	turndownService.addRule('mathInline', {
		filter: (node) => dataType(node, 'math-inline'),
		replacement: (_content, node: HTMLElement) => `$${node.getAttribute('data-latex') ?? ''}$`
	});
	turndownService.addRule('mathBlock', {
		filter: (node) => dataType(node, 'math-block'),
		replacement: (_content, node: HTMLElement) =>
			`\n$$\n${node.getAttribute('data-latex') ?? ''}\n$$\n`
	});
	turndownService.addRule('footnoteReference', {
		filter: (node) => dataType(node, 'footnote-reference'),
		replacement: (_content, node: HTMLElement) => `[^${node.getAttribute('data-label')}]`
	});
	turndownService.addRule('footnoteDefinition', {
		filter: (node) => dataType(node, 'footnote-definition'),
		replacement: (content, node: HTMLElement) =>
			`\n[^${node.getAttribute('data-label')}]: ${content.trim()}\n`
	});
	turndownService.addRule('noteEmbed', {
		filter: (node) => dataType(node, 'note-embed'),
		replacement: (content, node: HTMLElement) =>
			`\n![${node.textContent ?? ''}](${node.getAttribute('data-href')})\n`
	});

	import { onMount, onDestroy, tick, getContext, getAllContexts } from 'svelte';
	import { createEventDispatcher } from 'svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const componentContext = getAllContexts();
	const eventDispatch = createEventDispatcher();

	import {
		Fragment,
		DOMParser,
		DOMSerializer,
		Slice,
		type Node,
		type Schema
	} from 'prosemirror-model';
	import { EditorState, Plugin, PluginKey, TextSelection, Selection } from 'prosemirror-state';
	import { Decoration, DecorationSet } from 'prosemirror-view';
	import { Editor, Extension, markInputRule, markPasteRule, mergeAttributes } from '@tiptap/core';

	import { AIAutocompletion, setFollowUpSuggestion } from './RichTextInput/AutoCompletion.js';

	import StarterKit from '@tiptap/starter-kit';

	// Bubble and Floating menus are currently fixed to v2 due to styling issues in v3
	// TODO: Update to v3 when styling issues are resolved
	import BubbleMenu from '@tiptap/extension-bubble-menu';
	import FloatingMenu, { FloatingMenuView } from '@tiptap/extension-floating-menu';

	class MountedFloatingMenuView extends FloatingMenuView {
		updatePosition() {
			// Tiptap leaves a pending resize timer alive after destroying a menu.
			// Switching note tabs can destroy its view before that timer runs.
			if (this.editor.isDestroyed || this.view.isDestroyed) return;
			super.updatePosition();
		}
	}

	const MountedFloatingMenu = FloatingMenu.extend({
		addProseMirrorPlugins() {
			const element = this.options.element;
			if (!element) return [];
			return [
				new Plugin({
					key:
						typeof this.options.pluginKey === 'string'
							? new PluginKey(this.options.pluginKey)
							: this.options.pluginKey,
					view: (view) =>
						new MountedFloatingMenuView({ ...this.options, element, editor: this.editor, view })
				})
			];
		}
	});

	import { Table, TableKit } from '@tiptap/extension-table';
	import { ListKit } from '@tiptap/extension-list';
	import { Placeholder, CharacterCount } from '@tiptap/extensions';

	import Image from './RichTextInput/Image/index.js';
	import FileAttachment from './RichTextInput/FileAttachment';
	// import TiptapImage from '@tiptap/extension-image';

	import FileHandler from '@tiptap/extension-file-handler';
	import Typography from '@tiptap/extension-typography';
	import Highlight from '@tiptap/extension-highlight';
	import Link from '@tiptap/extension-link';
	import Code from '@tiptap/extension-code';
	import Italic from '@tiptap/extension-italic';
	import CodeBlockLowlight from '@tiptap/extension-code-block-lowlight';

	let mermaidInstance: any = null;
	const CopyableCodeBlock = CodeBlockLowlight.extend({
		addNodeView() {
			return ({ node, editor, getPos }) => {
				const dom = document.createElement('div');
				dom.className = 'relative my-6';
				const { dom: pre, contentDOM } = DOMSerializer.renderSpec(
					document,
					DOMSerializer.fromSchema(editor.schema).nodes[node.type.name](node)
				);
				(pre as HTMLElement).classList.add('hljs');
				(pre as HTMLElement).style.margin = '0';
				contentDOM!.className = contentDOM!.className.split(/\s/)[0];
				const button = document.createElement('button');
				button.type = 'button';
				button.contentEditable = 'false';
				button.className =
					'not-prose absolute end-2 top-2 rounded-lg px-2.5 py-1 text-xs font-normal text-base-600 hover:bg-base-100 dark:text-base-400 dark:hover:bg-base-850';
				button.textContent = $i18n.t('Copy');
				button.onclick = async () => {
					const pos = getPos();
					if (typeof pos !== 'number') return;
					const code = editor.state.doc.nodeAt(pos);
					if (!code) return;
					if (await copyToClipboard(code.textContent)) {
						toast.success($i18n.t('Copied to clipboard'));
					} else {
						toast.error($i18n.t('Could not copy to clipboard. Please try again.'));
					}
				};
				dom.append(button, pre);
				// Mermaid blocks show their diagram under the source, as Obsidian's live preview does.
				const preview = document.createElement('div');
				preview.className = 'not-prose mt-2 flex justify-center overflow-x-auto';
				preview.contentEditable = 'false';
				let current = node;
				let rendering = 0;
				const renderPreview = async () => {
					const run = ++rendering;
					if (messageInput || current.attrs.language !== 'mermaid' || !current.textContent.trim()) {
						preview.replaceChildren();
						return;
					}
					try {
						mermaidInstance ??= await initMermaid();
						const svg = await renderMermaidDiagram(mermaidInstance, current.textContent);
						if (run === rendering) preview.innerHTML = svg;
					} catch {
						if (run === rendering) preview.replaceChildren();
					}
				};
				dom.append(preview);
				renderPreview();
				return {
					dom,
					contentDOM: contentDOM as HTMLElement,
					update: (updated) => {
						if (updated.type !== current.type || updated.attrs.language !== current.attrs.language)
							return false;
						const changed = updated.textContent !== current.textContent;
						current = updated;
						if (changed) renderPreview();
						return true;
					},
					stopEvent: (event) => button.contains(event.target as globalThis.Node),
					ignoreMutation: (mutation) => preview.contains(mutation.target)
				};
			};
		}
	});

	// Use lookbehind so the backtick rule does not capture and delete the preceding character.
	// Upstream fix: https://github.com/ueberdosis/tiptap/pull/7124
	const backtickInputRegex = /(?<=\s|^)`([^`]+)`(?!`)$/;
	const backtickPasteRegex = /(?<!`)`([^`]+)`(?!`)/g;
	const FixedCode = Code.extend({
		addInputRules() {
			return [
				markInputRule({
					find: backtickInputRegex,
					type: this.type
				})
			];
		},
		addPasteRules() {
			return [
				markPasteRule({
					find: backtickPasteRegex,
					type: this.type
				})
			];
		}
	});

	const FixedLink = Link.extend({
		// Without the class in renderHTML, opening an old note would save it again.
		addMarkView() {
			return ({ mark }) => {
				const { dom, contentDOM } = DOMSerializer.renderSpec(
					document,
					mark.type.spec.toDOM!(mark, true)
				);
				(dom as HTMLElement).removeAttribute('class');
				return { dom: dom as HTMLElement, contentDOM };
			};
		}
	});

	const FixedTable = Table.extend({
		renderHTML(props) {
			const table = this.parent!(props) as any;
			// Stored column widths may be text.
			if (table[1].style.includes(';')) delete table[1].style;
			return table;
		}
	});

	// Prompt inputs need literal asterisks preserved, while toolbar-applied italic should still work.
	const PromptItalic = Italic.extend({
		addInputRules() {
			return [];
		},
		addPasteRules() {
			return [];
		}
	});

	import Mention from '@tiptap/extension-mention';
	import FormattingButtons from './RichTextInput/FormattingButtons.svelte';

	import { PASTED_TEXT_CHARACTER_LIMIT } from '$lib/constants';
	import { createLowlight } from 'lowlight';
	import plaintext from 'highlight.js/lib/languages/plaintext';
	import type { HLJSApi } from 'highlight.js';

	import type { SocketIOCollaborationProvider } from './RichTextInput/Collaboration';

	export let oncompositionstart = (e) => {};
	export let oncompositionend = (e) => {};
	export let onChange = (e) => {};

	const lowlight = createLowlight({ plaintext });
	const registerLanguages = (hljs: HLJSApi) =>
		lowlight.register(
			hljs.listLanguages().reduce(
				(obj, lang) => {
					obj[lang] = () => hljs.getLanguage(lang);
					return obj;
				},
				{} as Record<string, any>
			)
		);

	export let editor: Editor | null = null;
	$: eventDispatch('editor', editor);

	export let socket: import('socket.io-client').Socket | null = null;
	export let user: import('$lib/stores').SessionUser | null | undefined = null;
	export let files = [];

	export let documentId = '';

	export let className = 'input-prose min-h-fit h-full';
	export let placeholder: string | undefined = undefined;
	let _placeholder = '';

	$: if ((placeholder ?? $i18n.t('Type here...')) !== _placeholder) {
		setPlaceholder(placeholder ?? $i18n.t('Type here...'));
	}

	const setPlaceholder = (value: string) => {
		_placeholder = value;
		if (editor) {
			editor?.view.dispatch(editor.state.tr);
		}
	};

	export let richText = true;
	export let autoFormat = true;
	export let dragHandle = false;
	export let link = false;
	export let image = false;
	export let allowExternalImages = false;
	export let fileHandler = false;
	export let attachments = false;
	export let suggestions: Partial<import('@tiptap/suggestion').SuggestionOptions>[] | null = null;

	export let onFileDrop = (currentEditor, files, pos) => {
		files.forEach((file) => {
			const fileReader = new FileReader();

			fileReader.readAsDataURL(file);
			fileReader.onload = () => {
				currentEditor
					.chain()
					.insertContentAt(pos, {
						type: 'image',
						attrs: {
							src: fileReader.result
						}
					})
					.focus()
					.run();
			};
		});
	};

	export let onFilePaste = (currentEditor, files, htmlContent) => {
		files.forEach((file) => {
			if (htmlContent) {
				// if there is htmlContent, stop manual insertion & let other extensions handle insertion via inputRule
				// you could extract the pasted file from this url string and upload it to a server for example
				console.log(htmlContent); // eslint-disable-line no-console
				return false;
			}

			const fileReader = new FileReader();

			fileReader.readAsDataURL(file);
			fileReader.onload = () => {
				currentEditor
					.chain()
					.insertContentAt(currentEditor.state.selection.anchor, {
						type: 'image',
						attrs: {
							src: fileReader.result
						}
					})
					.focus()
					.run();
			};
		});
	};

	const getMentionText = ({ node, suggestion }) => {
		const id = node.attrs.id ?? '';
		const label = node.attrs.label ?? id;
		const ch = node.attrs.mentionSuggestionChar ?? suggestion?.char ?? '@';
		const char = ch === '/' ? '$' : ch;
		return `${char}${label}`;
	};

	// Plain-text mode still preserves mention identities from the clipboard's HTML.
	const plainMentionPaste = (slice: Slice, schema: Schema): Slice | null => {
		const lines: Node[][] = [[]];
		let hasMention = false;
		let firstBlock = true;
		slice.content.descendants((node) => {
			if (node.isTextblock) {
				if (!firstBlock) lines.push([]);
				firstBlock = false;
			}
			if (node.type.name === 'mention') {
				hasMention = true;
				lines[lines.length - 1].push(node.mark([]));
				return false;
			}
			if (node.isText) lines[lines.length - 1].push(schema.text(node.text!));
			else if (node.type.name === 'hardBreak') lines.push([]);
		});
		if (!hasMention) return null;
		const paragraphs = lines.map((nodes) => schema.nodes.paragraph.create(null, nodes));
		return new Slice(Fragment.fromArray(paragraphs), 1, 1);
	};

	const plainTextPaste = (text: string, schema: Schema): Slice => {
		const paragraphs = text
			.split('\n')
			.map((line) => schema.nodes.paragraph.create(null, line ? schema.text(line) : undefined));
		return new Slice(Fragment.fromArray(paragraphs), 1, 1);
	};

	export let onSelectionUpdate = (e) => {};

	export let id = '';
	export let value = '';
	export let html = '';

	export let json = false;
	export let raw = false;
	export let editable = true;
	export let extensions: import('@tiptap/core').AnyExtension[] = [];
	export let collaboration = false;

	export let showFormattingToolbar = true;
	/** Adds a comment action to the selection toolbar. */
	export let onComment: (() => void) | null = null;

	export let preserveBreaks = false;
	export let generateAutoCompletion: Function = async () => null;
	export let autocomplete = false;
	export let followUpSuggestion = '';

	$: if (editor && !editor.isDestroyed) {
		setFollowUpSuggestion(editor.view, followUpSuggestion);
	}

	export let messageInput = false;
	export let autofocus = true;
	export let shiftEnter = false;
	export let largeTextAsFile = false;
	export let insertPromptAsRichText = false;
	export let floatingMenuPlacement = 'bottom-start';
	/** The toolbar on an empty line; off, it shows only for a selection. */
	export let floatingMenu = true;

	// Avoid opening the mobile keyboard, stealing focus from the call overlay, or focusing an input that opts out.
	$: suppressAutoFocus = (messageInput && ($mobile || $voiceCall)) || !autofocus;

	let content = null;
	let htmlValue = '';
	let jsonValue = '';
	let mdValue = '';

	const serializeContent = (richText: boolean) => {
		if (!editor) return;

		htmlValue = editor.getHTML();
		jsonValue = editor.getJSON();

		if (richText) {
			mdValue = turndownService
				.turndown(
					htmlValue
						.replace(/<p><\/p>/g, '<br/>')
						.replace(/ {2,}/g, (m) => m.replace(/ /g, '\u00a0'))
				)
				.replace(/^ {2}$/gm, '')
				.replace(/\u00a0/g, ' ');
		} else {
			mdValue = turndownService
				.turndown(
					htmlValue
						// Replace empty paragraphs with line breaks
						.replace(/<p><\/p>/g, '<br/>')
						// Replace multiple spaces with non-breaking spaces
						.replace(/ {2,}/g, (m) => m.replace(/ /g, '\u00a0'))
						// Hide tabs in a private-use character; turndown collapses them otherwise.
						.replace(/\t/g, '\ue000')
				)
				.replace(/^ {2}$/gm, '')
				// Convert non-breaking spaces back to regular spaces for markdown
				.replace(/\u00a0/g, ' ')
				.replace(/\ue000/g, '\t');
		}
	};

	$: serializeContent(richText);

	let provider: SocketIOCollaborationProvider | null = null;
	export let cursorTarget = null;
	$: if (cursorTarget && editor) {
		const target = cursorTarget;
		cursorTarget = null;
		if (provider) provider.revealCursor(target);
		else
			editor.commands.focus(Math.min(target.cursor_position ?? 0, editor.state.doc.content.size));
	}
	/** Markdown for editor HTML, as this input writes it, for content made outside the editor. */
	export const htmlToMarkdown = (html: string) => turndownService.turndown(html);

	export const flush = async () => {
		await tick();
		await provider?.flush();
	};

	let floatingMenuElement: Element | null = null;
	let bubbleMenuElement: Element | null = null;
	let formattingMenuContainer: HTMLElement | undefined;
	let formattingDismissed = false;
	let element: Element | null = null;

	let pendingUpdate = null;
	let destroyed = false;

	const options = {
		throwOnError: false
	};

	$: if (editor) {
		editor.setOptions({
			editable: editable
		});
	}

	$: if (value === null && html !== null && editor && !provider) {
		editor.commands.setContent(html);
	}

	export const getWordAtDocPos = () => {
		if (!editor) return '';
		const { state } = editor.view;
		const pos = state.selection.from;
		const doc = state.doc;
		const resolvedPos = doc.resolve(pos);
		const textBlock = resolvedPos.parent;
		const paraStart = resolvedPos.start();
		const text = textBlock.textContent;
		const offset = resolvedPos.parentOffset;

		let wordStart = offset,
			wordEnd = offset;
		while (wordStart > 0 && !/\s/.test(text[wordStart - 1])) wordStart--;
		while (wordEnd < text.length && !/\s/.test(text[wordEnd])) wordEnd++;

		const word = text.slice(wordStart, wordEnd);

		return word;
	};

	// Returns {start, end} of the word at pos
	function getWordBoundsAtPos(doc, pos) {
		const resolvedPos = doc.resolve(pos);
		const textBlock = resolvedPos.parent;
		const paraStart = resolvedPos.start();
		const text = textBlock.textContent;

		const offset = resolvedPos.parentOffset;
		let wordStart = offset,
			wordEnd = offset;
		while (wordStart > 0 && !/\s/.test(text[wordStart - 1])) wordStart--;
		while (wordEnd < text.length && !/\s/.test(text[wordEnd])) wordEnd++;
		return {
			start: paraStart + wordStart,
			end: paraStart + wordEnd
		};
	}

	export const replaceCommandWithText = async (text) => {
		const { state, dispatch } = editor.view;
		const { selection } = state;
		const pos = selection.from;

		// Get the plain text of this document
		// const docText = state.doc.textBetween(0, state.doc.content.size, '\n', '\n');

		// Find the word boundaries at cursor
		const { start, end } = getWordBoundsAtPos(state.doc, pos);

		let tr = state.tr;

		if (insertPromptAsRichText) {
			const htmlContent = DOMPurify.sanitize(
				marked
					.parse(text, {
						async: false,
						breaks: true,
						gfm: true
					})
					.trim()
			);

			// Give the sanitized HTML a temporary home while the parser unpacks it.
			const tempDiv = document.createElement('div');
			tempDiv.innerHTML = htmlContent;

			// Convert HTML to ProseMirror nodes
			const fragment = DOMParser.fromSchema(state.schema).parse(tempDiv);

			// Unpack the fragment; paragraph wrappers come off in the loop below.
			const content = fragment.content;
			let nodesToInsert = [];

			content.forEach((node) => {
				if (node.type.name === 'paragraph') {
					// Keep the paragraph contents; leave the packing material behind.
					nodesToInsert.push(...node.content.content);
				} else {
					nodesToInsert.push(node);
				}
			});

			tr = tr.replaceWith(start, end, nodesToInsert);
			// Park the caret after the inserted nodes, not back at the loading dock.
			const newPos = start + nodesToInsert.reduce((sum, node) => sum + node.nodeSize, 0);
			tr = tr.setSelection(Selection.near(tr.doc.resolve(newPos)));
		} else {
			if (text.includes('\n')) {
				// Keep the first line inline and wrap subsequent lines in paragraphs.
				const lines = text.split('\n');
				const nodes = lines.map(
					(line, index) =>
						index === 0
							? state.schema.text(line ? line : []) // First line is plain text
							: state.schema.nodes.paragraph.create({}, line ? state.schema.text(line) : undefined) // Subsequent lines are paragraphs
				);

				// Replace the current word in the pending transaction; dispatch after setting the selection.
				tr = tr.replaceWith(start, end, nodes);

				let newSelectionPos;

				// Sum node sizes from the insertion point to locate the end of the inserted content.
				let lastPos = start;
				for (let i = 0; i < nodes.length; i++) {
					lastPos += nodes[i].nodeSize;
				}
				// Use that boundary to find the nearest valid text selection below.
				newSelectionPos = lastPos;

				tr = tr.setSelection(TextSelection.near(tr.doc.resolve(newSelectionPos)));
			} else {
				tr = tr.replaceWith(
					start,
					end, // replace this range
					text !== '' ? state.schema.text(text) : []
				);

				tr = tr.setSelection(
					state.selection.constructor.near(tr.doc.resolve(start + text.length + 1))
				);
			}
		}

		dispatch(tr);

		await tick();
		// selectNextTemplate(state, dispatch);
	};

	export const setText = (text: string) => {
		if (!editor || !editor.view) return;

		if (text === '') {
			editor.commands.clearContent();
		} else {
			// Convert each line to a <p>, replacing mention tags with proper
			// TipTap mention spans that the editor's DOMParser will recognise.
			const lines = text.split('\n');
			const htmlContent = lines
				.map((line) => {
					if (!line) return '<p></p>';
					// Escape HTML entities in the line FIRST so we don't corrupt
					// user text that happens to contain < or >, then re-inject
					// the mention spans.
					const escaped = line.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
					// Now replace the escaped mention patterns back into real spans
					const withMentions = escaped.replace(
						/&lt;([@#$])([^|&\s]+)(?:\|([^&]*?))?&gt;|&lt;\/([\w.\-:/]+)\|([^&]*?)&gt;/g,
						(match, ch, id, label, slashSkillId, slashSkillLabel) => {
							const mentionChar = ch || '$';
							const mentionId = id || slashSkillId;
							if (
								mentionChar === '$' &&
								![...($skills ?? []), ...($machineSkills ?? [])].some(
									(skill) => skill.id === mentionId && skill.is_active
								)
							) {
								return match;
							}
							const display = (label || slashSkillLabel)?.length
								? label || slashSkillLabel
								: mentionId;
							const dataId = (label || slashSkillLabel)?.length
								? `${mentionId}|${display}`
								: mentionId;
							return `<span class="mention" data-type="mention" data-id="${dataId}" data-label="${display}" data-mention-suggestion-char="${mentionChar}">${mentionChar}${display}</span>`;
						}
					);
					return `<p>${withMentions}</p>`;
				})
				.join('');

			// Keep leading and trailing spaces, which the HTML parser would otherwise collapse.
			editor.commands.setContent(htmlContent, { parseOptions: { preserveWhitespace: 'full' } });
		}

		selectNextTemplate(editor.view.state, editor.view.dispatch);

		// Ensure the editor is still valid before trying to focus
		if (!suppressAutoFocus) {
			focus();
		}
	};

	export const insertContent = (content) => {
		if (!editor || !editor.view) return;
		const { state, view } = editor;
		const { schema, tr } = state;

		// If content is a string, convert it to a ProseMirror node
		const htmlContent = marked.parse(content);

		// insert the HTML content at the current selection
		editor.commands.insertContent(htmlContent);

		focus();
	};

	// Convert text to ProseMirror nodes, using hardBreak for newlines
	const textToNodes = (state, text) => {
		if (!text.includes('\n')) return state.schema.text(text);
		const nodes = [];
		text.split('\n').forEach((line, i) => {
			if (i > 0) nodes.push(state.schema.nodes.hardBreak.create());
			if (line) nodes.push(state.schema.text(line));
		});
		return nodes;
	};

	export const replaceVariables = (variables) => {
		if (!editor || !editor.view) return;
		const { state, view } = editor;
		const { doc } = state;

		// Create a transaction to replace variables
		let tr = state.tr;
		let offset = 0; // Track position changes due to text length differences

		// Collect all replacements first to avoid position conflicts
		const replacements = [];

		doc.descendants((node, pos) => {
			if (node.isText && node.text) {
				const text = node.text;
				const replacedText = text.replace(/{{([^|{}]+)(?:\|[^{}]*)?}}/g, (match, varName) => {
					const trimmedVarName = varName.trim();
					return variables.hasOwnProperty(trimmedVarName)
						? String(variables[trimmedVarName])
						: match;
				});

				if (replacedText !== text) {
					replacements.push({
						from: pos,
						to: pos + text.length,
						text: replacedText
					});
				}
			}
		});

		// Apply replacements in reverse order to maintain correct positions
		replacements.reverse().forEach(({ from, to, text }) => {
			tr = tr.replaceWith(from, to, text !== '' ? textToNodes(state, text) : []);
		});

		// Only dispatch if there are changes
		if (replacements.length > 0) {
			view.dispatch(tr);
		}
	};

	export const focus = (options: FocusOptions = {}) => {
		if (editor && editor.view) {
			// Retired editors do not take focus requests.
			if (editor.isDestroyed) {
				return;
			}

			try {
				if (options.preventScroll && editor.view.dom instanceof HTMLElement) {
					editor.view.dom.focus(options);
				} else {
					editor.view.focus();
					// Bring the selection into view; the caret should not play hide-and-seek.
					editor.view.dispatch(editor.view.state.tr.scrollIntoView());
				}
			} catch (e) {
				// sometimes focusing throws an error, ignore
				console.warn('Error focusing editor', e);
			}
		}
	};

	// Function to find the next template in the document
	function findNextTemplate(doc, from = 0) {
		const patterns = [{ start: '{{', end: '}}' }];

		let result = null;

		doc.nodesBetween(from, doc.content.size, (node, pos) => {
			if (result) return false; // Stop if we've found a match
			if (node.isText) {
				const text = node.text;
				let index = Math.max(0, from - pos);
				while (index < text.length) {
					for (const pattern of patterns) {
						if (text.startsWith(pattern.start, index)) {
							const endIndex = text.indexOf(pattern.end, index + pattern.start.length);
							if (endIndex !== -1) {
								result = {
									from: pos + index,
									to: pos + endIndex + pattern.end.length
								};
								return false; // Stop searching
							}
						}
					}
					index++;
				}
			}
		});

		return result;
	}

	// Function to select the next template in the document
	function selectNextTemplate(state, dispatch) {
		const { doc, selection } = state;
		const from = selection.to;
		let template = findNextTemplate(doc, from);

		if (!template) {
			// If not found, search from the beginning
			template = findNextTemplate(doc, 0);
		}

		if (template) {
			if (dispatch) {
				const tr = state.tr.setSelection(TextSelection.create(doc, template.from, template.to));
				dispatch(tr);

				// Scroll to the selected template
				dispatch(
					tr.scrollIntoView().setMeta('preventScroll', true) // Prevent default scrolling behavior
				);
			}
			return true;
		}
		return false;
	}

	export const setContent = (content) => {
		editor.commands.setContent(content);
	};

	const selectTemplate = () => {
		if (value !== '') {
			// After updating the state, try to find and select the next template
			setTimeout(() => {
				if (destroyed || !editor || editor.isDestroyed) return;
				const templateFound = selectNextTemplate(editor.view.state, editor.view.dispatch);
				if (!templateFound && !suppressAutoFocus) {
					editor.commands.focus('end');
				}
			}, 0);
		}
	};

	const SelectionDecoration = Extension.create({
		name: 'selectionDecoration',
		addProseMirrorPlugins() {
			return [
				new Plugin({
					key: new PluginKey('selection'),
					props: {
						decorations: (state) => {
							const { selection } = state;
							const { isFocused } = this.editor;

							if (isFocused || selection.empty) {
								return null;
							}

							return DecorationSet.create(state.doc, [
								Decoration.inline(selection.from, selection.to, {
									class: 'editor-selection'
								})
							]);
						}
					}
				})
			];
		}
	});

	import { listDragHandlePlugin } from './RichTextInput/listDragHandlePlugin.js';
	import BlockHandle from './RichTextInput/BlockHandle.svelte';

	const ListItemDragHandle = Extension.create({
		name: 'listItemDragHandle',
		addProseMirrorPlugins() {
			return [
				listDragHandlePlugin({
					itemTypeNames: ['listItem', 'taskItem'],
					getEditor: () => this.editor
				})
			];
		}
	});

	onMount(() => {
		// Read-only viewers join for presence without starting the editing provider.
		if (!collaboration || editable || !documentId || !socket || !user) return;
		const presenceSocket = socket;
		const presenceDocumentId = documentId;
		const join = () =>
			presenceSocket.emit('ydoc:document:join', { document_id: presenceDocumentId });
		presenceSocket.on('connect', join);
		if (presenceSocket.connected) join();
		return () => {
			presenceSocket.off('connect', join);
			if (presenceSocket.connected) {
				presenceSocket.emit('ydoc:document:leave', { document_id: presenceDocumentId });
			}
		};
	});

	onMount(async () => {
		content = value;

		if (json) {
			if (!content) {
				content = html ? html : null;
			}
		} else {
			if (preserveBreaks) {
				turndownService.addRule('preserveBreaks', {
					filter: 'br', // Target <br> elements
					replacement: function (content) {
						return '<br/>';
					}
				});
			}

			if (!raw) {
				async function tryParse(value, attempts = 3, interval = 100) {
					try {
						// Try parsing the value
						return marked.parse(value.replaceAll(`\n<br/>`, `<br/>`), {
							breaks: false
						});
					} catch (error) {
						// If no attempts remain, fallback to plain text
						if (attempts <= 1) {
							return value;
						}
						// Wait for the interval, then retry
						await new Promise((resolve) => setTimeout(resolve, interval));
						return tryParse(value, attempts - 1, interval); // Recursive call
					}
				}

				// Usage example
				content = await tryParse(value);
			}
		}

		if (richText && !messageInput) {
			const { default: hljs } = await import('highlight.js');
			registerLanguages(hljs);
		}

		if (collaboration && editable && documentId && socket && user) {
			const { SocketIOCollaborationProvider } = await import('./RichTextInput/Collaboration');
			if (destroyed) return;
			provider = new SocketIOCollaborationProvider(documentId, socket, user, content);
		}
		if (destroyed) return;
		if (richText && showFormattingToolbar) {
			formattingMenuContainer = document.body.appendChild(document.createElement('div'));
			bubbleMenuElement?.remove();
			floatingMenuElement?.remove();
		}
		editor = new Editor({
			element: element,
			extensions: [
				...extensions,
				StarterKit.configure({
					link: false,
					code: false, // Disabled in favor of FixedCode (see workaround above)
					...(messageInput ? { italic: false } : {}),
					// When rich text is on, ListKit + CodeBlockLowlight provide these.
					// Disable StarterKit's equivalents to avoid duplicate extension names.
					...(richText
						? {
								codeBlock: false,
								bulletList: false,
								orderedList: false,
								listItem: false,
								listKeymap: false
							}
						: {}),
					// When rich text is off, disable Strike from StarterKit so we can
					// re-add it below without its Mod-Shift-s shortcut (which conflicts
					// with the Toggle Sidebar shortcut). When rich text is on, the user
					// can undo strikethrough via the toolbar, so the shortcut is fine.
					...(richText ? {} : { strike: false })
				}),
				FixedCode,
				...(link ? [FixedLink.configure({ autolink: autoFormat, linkOnPaste: autoFormat })] : []),
				...(messageInput ? [PromptItalic] : []),
				...(dragHandle ? [ListItemDragHandle] : []),
				Placeholder.configure({ placeholder: () => _placeholder, showOnlyWhenEditable: false }),
				...(messageInput ? [] : [SelectionDecoration]),

				...(richText
					? [
							CopyableCodeBlock.configure({
								// Auto-detecting the language freezes long documents.
								lowlight: {
									...lowlight,
									// tiptap checks highlight.js's global registry, which may list languages this lowlight lacks.
									highlight: (language: string, code: string) =>
										lowlight.highlight(
											lowlight.registered(language) ? language : 'plaintext',
											code
										),
									highlightAuto: (code: string) => lowlight.highlight('plaintext', code)
								}
							}),
							Typography,
							FixedTable.configure({ resizable: true }),
							TableKit.configure({ table: false }),
							ListKit.configure({
								taskItem: {
									nested: true
								}
							})
						]
					: []),
				...(suggestions
					? [
							Mention.configure({
								HTMLAttributes: { class: 'mention' },
								renderText: getMentionText,
								renderHTML: ({ options, node, suggestion }) => [
									'span',
									options.HTMLAttributes,
									getMentionText({ node, suggestion })
								],
								suggestions: suggestions
							})
						]
					: []),

				CharacterCount.configure({}),
				...(image
					? [Image.configure({ allowBase64: attachments, allowExternal: allowExternalImages })]
					: []),
				...(attachments ? [FileAttachment.configure({ context: componentContext })] : []),
				...(fileHandler
					? [
							FileHandler.configure({
								onDrop: onFileDrop,
								onPaste: onFilePaste
							})
						]
					: []),
				...(autocomplete || messageInput
					? [
							AIAutocompletion.configure({
								generateCompletion: async (text) => {
									if (!autocomplete || text.trim().length === 0) {
										return null;
									}

									const suggestion = await generateAutoCompletion(text).catch(() => null);
									if (!suggestion || suggestion.trim().length === 0) {
										return null;
									}

									return suggestion;
								}
							})
						]
					: []),
				...(richText && showFormattingToolbar
					? [
							BubbleMenu.configure({
								element: bubbleMenuElement,
								appendTo: formattingMenuContainer,
								options: {
									strategy: 'fixed',
									placement: 'top',
									offset: 2
								},
								shouldShow: ({ editor, view, state, oldState, from, to }) => {
									// safety check
									if (!editor || !editor.view || editor.isDestroyed) {
										return false;
									}
									// Only show when editor is focused and text is selected
									return view.hasFocus() && from !== to;
								}
							}),
							...(floatingMenu
								? [
										MountedFloatingMenu.configure({
											element: floatingMenuElement,
											appendTo: formattingMenuContainer,
											options: {
												strategy: 'fixed',
												placement: floatingMenuPlacement,
												offset: 4
											},
											shouldShow: ({ editor, view, state, oldState }) => {
												// safety check
												if (!editor || !editor.view || editor.isDestroyed) {
													return false;
												}
												const { selection } = state;
												const { $anchor, empty } = selection;
												const isRootDepth = $anchor.depth === 1;
												const isEmptyTextBlock =
													$anchor.parent.isTextblock &&
													!$anchor.parent.type.spec.code &&
													!$anchor.parent.textContent &&
													$anchor.parent.childCount === 0;

												// Only show on empty paragraphs at root depth
												return (
													view.hasFocus() &&
													empty &&
													isRootDepth &&
													isEmptyTextBlock &&
													editor.isEditable
												);
											}
										})
									]
								: [])
						]
					: []),
				...(collaboration && provider ? [provider.getEditorExtension()] : [])
			],
			content: provider ? undefined : content,
			editable,
			autofocus: autofocus && messageInput && !$mobile && !$voiceCall,
			onTransaction: ({ transaction }) => {
				if (!editor) return;

				// Defer Svelte reactivity trigger to rAF so we don't interleave
				// DOM reads/writes with ProseMirror's updateStateInner.
				if (!pendingUpdate) {
					pendingUpdate = requestAnimationFrame(() => {
						pendingUpdate = null;
						if (editor && !editor.isDestroyed) {
							editor = editor;
						}
					});
				}

				// Compare the final document to include changes from appended transactions.
				if (jsonValue === '' || transaction.before !== editor.state.doc) {
					serializeContent(richText);
				}

				onChange({
					html: htmlValue,
					json: jsonValue,
					md: mdValue
				});
				if (transaction.getMeta('paste')) eventDispatch('pasted');

				if (json) {
					value = jsonValue;
				} else {
					if (raw) {
						value = htmlValue;
					} else {
						if (value !== (preserveBreaks ? mdValue : mdValue.replace(/<br\/>/g, ''))) {
							value = preserveBreaks ? mdValue : mdValue.replace(/<br\/>/g, '');

							// check if the node is paragraph as well
							if (editor.isActive('paragraph')) {
								if (value === '') {
									editor.commands.clearContent();
								}
							}
						}
					}
				}
			},
			editorProps: {
				// the tiptap placeholder never becomes the field's accessible name;
				// function form so a placeholder change is picked up after mount
				attributes: () => ({
					id,
					role: 'textbox',
					'aria-multiline': 'true',
					'aria-label': _placeholder
				}),
				transformPasted: (slice) => {
					const stripMentionLinks = (fragment: Fragment): Fragment => {
						const nodes: Node[] = [];
						fragment.forEach((node) => {
							nodes.push(
								node.type.name === 'mention'
									? node.mark(
											node.marks.filter((mark) => !['link', 'underline'].includes(mark.type.name))
										)
									: node.isLeaf
										? node
										: node.copy(stripMentionLinks(node.content))
							);
						});
						return Fragment.fromArray(nodes);
					};
					return new Slice(stripMentionLinks(slice.content), slice.openStart, slice.openEnd);
				},
				handleDrop: (view, event) => {
					// Intercept sidebar chat item drops to prevent ProseMirror
					// from inserting the raw JSON as text. The actual handling
					// (adding as Reference Chat) is done by MessageInput's onDrop.
					const textData = event.dataTransfer?.getData('text/plain');
					if (textData) {
						try {
							const data = JSON.parse(textData);
							if (data.type === 'chat' && data.id) {
								// Swallow the drop — let the parent handler deal with it
								return true;
							}
							// A note dragged from the notes list links to it where it lands.
							if (data.type === 'note' && data.id) {
								const noteLink = view.state.schema.nodes.noteLink;
								const pos = view.posAtCoords({ left: event.clientX, top: event.clientY })?.pos;
								if (noteLink && pos !== undefined && editable) {
									event.preventDefault();
									view.dispatch(
										view.state.tr.insert(
											pos,
											noteLink.create({ noteId: data.id, title: data.title })
										)
									);
								}
								return true;
							}
						} catch (_) {
							// Not JSON, let ProseMirror handle normally
						}
					}
					return false;
				},
				handlePaste: (view, event, slice) => {
					// Paste literal text when automatic formatting is disabled.
					if (!richText || !autoFormat) {
						// Discard formatting while retaining explicit mention identities.
						event.preventDefault();
						const { state, dispatch } = view;

						const plainText = (event.clipboardData?.getData('text/plain') ?? '').replace(
							/\r\n/g,
							'\n'
						);

						if (state.selection.$from.parent.type.spec.code) {
							dispatch(state.tr.insertText(plainText).scrollIntoView());
							return true;
						}

						const mentions = plainMentionPaste(slice, state.schema);
						if (mentions) {
							dispatch(state.tr.replaceSelection(mentions).setMeta('paste', true).scrollIntoView());
							return true;
						}

						dispatch(
							state.tr
								.replaceSelection(plainTextPaste(plainText, state.schema))
								.setMeta('paste', true)
								.scrollIntoView()
						);

						return true; // handled
					}

					return false;
				},
				handleDOMEvents: {
					compositionstart: (view, event) => {
						oncompositionstart(event);
						return false;
					},
					compositionend: (view, event) => {
						oncompositionend(event);
						return false;
					},
					beforeinput: (view, event) => {
						// Workaround for Gboard's clipboard suggestion strip which sends
						// multi-line pastes as 'insertText' rather than a standard paste event.
						const isAndroid = /Android/i.test(navigator.userAgent);
						if (isAndroid && event.inputType === 'insertText' && event.data?.includes('\n')) {
							event.preventDefault();

							const { state, dispatch } = view;
							const plainText = event.data.replace(/\r\n/g, '\n');
							const tr = state.selection.$from.parent.type.spec.code
								? state.tr.insertText(plainText)
								: state.tr.replaceSelection(plainTextPaste(plainText, state.schema));
							dispatch(tr.scrollIntoView());
							return true;
						}
						return false;
					},
					focus: (view, event) => {
						eventDispatch('focus', { event });
						return false;
					},
					keyup: (view, event) => {
						eventDispatch('keyup', { event });
						return false;
					},
					keydown: (view, event) => {
						if (messageInput) {
							// Check if the current selection is inside a structured block (like codeBlock or list)
							const { state } = view;
							const { $head } = state.selection;

							// Recursive function to check ancestors for specific node types
							function isInside(nodeTypes: string[]): boolean {
								let currentNode = $head;
								while (currentNode) {
									if (nodeTypes.includes(currentNode.parent.type.name)) {
										return true;
									}
									if (!currentNode.depth) break; // Stop if we reach the top
									currentNode = state.doc.resolve(currentNode.before()); // Move to the parent node
								}
								return false;
							}

							// Handle Tab Key
							if (event.key === 'Tab') {
								const isInCodeBlock = isInside(['codeBlock']);

								if (isInCodeBlock) {
									// Handle tab in code block - insert tab character or spaces
									const tabChar = '\t'; // or '    ' for 4 spaces
									editor.commands.insertContent(tabChar);
									event.preventDefault();
									return true; // Prevent further propagation
								} else {
									const handled = selectNextTemplate(view.state, view.dispatch);
									if (handled) {
										event.preventDefault();
										return true;
									}
								}
							}

							if (event.key === 'Enter') {
								const isCtrlPressed = event.ctrlKey || event.metaKey; // metaKey is for Cmd key on Mac

								const { state } = view;
								const { $from } = state.selection;
								const lineStart = $from.start();
								const lineEnd = $from.end();
								const lineText = state.doc.textBetween(lineStart, lineEnd, '\n', '\0').trim();
								if (event.shiftKey && !isCtrlPressed) {
									if (lineText.startsWith('```')) {
										// Fix GitHub issue #16337: prevent backtick removal for lines starting with ```
										return false; // Let ProseMirror handle the Enter key normally
									}

									editor.commands.enter(); // Insert a new line
									view.dispatch(view.state.tr.scrollIntoView()); // Move viewport to the cursor
									event.preventDefault();
									return true;
								} else {
									const isInCodeBlock = isInside(['codeBlock']);
									const isInList = isInside(['listItem', 'bulletList', 'orderedList', 'taskList']);
									const isInHeading = isInside(['heading']);

									console.log({ isInCodeBlock, isInList, isInHeading });

									if (isInCodeBlock || isInList || isInHeading) {
										// Let ProseMirror handle the normal Enter behavior
										return false;
									}

									const suggestionsElement = document.getElementById('suggestions-container');
									if (lineText.startsWith('#') && suggestionsElement) {
										console.log('Letting heading suggestion handle Enter key');
										return true;
									}
								}
							}

							// Handle shift + Enter for a line break
							if (shiftEnter) {
								if (event.key === 'Enter' && event.shiftKey && !event.ctrlKey && !event.metaKey) {
									editor.commands.setHardBreak(); // Insert a hard break
									view.dispatch(view.state.tr.scrollIntoView()); // Move viewport to the cursor
									event.preventDefault();
									return true;
								}
							}
						}
						eventDispatch('keydown', { event });
						return false;
					},
					paste: (view, event) => {
						if (event.clipboardData) {
							const plainText = event.clipboardData.getData('text/plain');
							if (plainText) {
								if (largeTextAsFile && plainText.length > PASTED_TEXT_CHARACTER_LIMIT) {
									// Delegate handling of large text pastes to the parent component.
									eventDispatch('paste', { event });
									event.preventDefault();
									return true;
								}

								// Workaround for mobile WebViews that strip line breaks when pasting from
								// clipboard suggestions (e.g., Gboard clipboard history).
								const isMobile = /Android|iPhone|iPad|iPod|Windows Phone/i.test(
									navigator.userAgent
								);
								const isWebView =
									typeof window !== 'undefined' &&
									(/wv/i.test(navigator.userAgent) || // Standard Android WebView flag
										(navigator.userAgent.includes('Android') &&
											!navigator.userAgent.includes('Chrome')) || // Other generic Android WebViews
										(navigator.userAgent.includes('Safari') &&
											!navigator.userAgent.includes('Version'))); // iOS WebView (in-app browsers)

								if (isMobile && isWebView && plainText.includes('\n')) {
									const { state, dispatch } = view;
									const normalizedText = plainText.replace(/\r\n/g, '\n');
									const tr = (
										state.selection.$from.parent.type.spec.code
											? state.tr.insertText(normalizedText)
											: state.tr.replaceSelection(plainTextPaste(normalizedText, state.schema))
									).setMeta('paste', true);
									dispatch(tr.scrollIntoView());
									event.preventDefault();
									return true;
								}
								// Let ProseMirror handle normal text paste in non-problematic environments.
								return false;
							}

							// Delegate image paste handling to the parent component.
							const hasImageFile = Array.from(event.clipboardData.files).some((file) =>
								file.type.startsWith('image/')
							);
							// Fallback for cases where an image is in dataTransfer.items but not clipboardData.files.
							const hasImageItem = Array.from(event.clipboardData.items).some((item) =>
								item.type.startsWith('image/')
							);

							const hasFile = Array.from(event.clipboardData.files).length > 0;

							if (hasImageFile || hasImageItem || hasFile) {
								eventDispatch('paste', { event });
								event.preventDefault();
								return true;
							}
						}
						// For all other cases, let ProseMirror perform its default paste behavior.
						view.dispatch(view.state.tr.scrollIntoView());
						return false;
					},
					copy: (view, event: ClipboardEvent) => {
						if (!event.clipboardData) return false;
						if (richText) return false; // Let ProseMirror handle normal copy in rich text mode

						const { state } = view;
						const { from, to } = state.selection;

						// Only take the selected text & HTML, not the full doc
						const plain = state.doc.textBetween(from, to, '\n');
						const slice = state.doc.cut(from, to);
						const html = editor.schema ? editor.getHTML(slice) : editor.getHTML(); // depending on your editor API

						event.clipboardData.setData('text/plain', plain);
						event.clipboardData.setData('text/html', html);

						event.preventDefault();
						return true;
					}
				}
			},
			onBeforeCreate: ({ editor }) => {
				if (files) {
					editor.storage.files = files;
				}
			},
			onSelectionUpdate: (event) => {
				formattingDismissed = false;
				onSelectionUpdate(event);
			},
			enableInputRules: richText && autoFormat,
			enablePasteRules: richText && autoFormat
		});

		provider?.setEditor(editor, () => ({ md: mdValue, html: htmlValue, json: jsonValue }));

		if (messageInput) {
			selectTemplate();
		}

		if (richText && messageInput) {
			const { default: hljs } = await import('highlight.js');
			if (destroyed) return;
			registerLanguages(hljs);
			const { tr } = editor.state;
			editor.state.doc.descendants((node, pos) => {
				if (node.type.name === 'codeBlock') tr.setNodeMarkup(pos, undefined, node.attrs);
			});
			if (tr.docChanged) editor.view.dispatch(tr.setMeta('addToHistory', false));
		}
	});

	onDestroy(() => {
		destroyed = true;
		if (pendingUpdate) {
			cancelAnimationFrame(pendingUpdate);
		}

		if (provider) {
			provider.destroy();
		}

		if (editor) {
			editor.destroy();
			editor = null;
		}
		formattingMenuContainer?.remove();
	});

	$: if (value !== null && editor && !collaboration) {
		onValueChange();
	}

	const onValueChange = () => {
		if (!editor) return;

		if (value !== '' && value === jsonValue) return;

		const editorJsonValue = editor.getJSON();
		const htmlValue = editor.getHTML();
		let mdValue = turndownService
			.turndown(
				(preserveBreaks ? htmlValue.replace(/<p><\/p>/g, '<br/>') : htmlValue).replace(
					/ {2,}/g,
					(m) => m.replace(/ /g, '\u00a0')
				)
			)
			.replace(/^ {2}$/gm, '')
			.replace(/\u00a0/g, ' ');

		if (value === '') {
			editor.commands.clearContent(); // Clear content if value is empty
			selectTemplate();

			return;
		}

		if (json) {
			if (!equalEditorJSON(value, editorJsonValue)) {
				editor.commands.setContent(value);
				selectTemplate();
			}
		} else {
			if (raw) {
				if (value !== htmlValue) {
					editor.commands.setContent(value);
					selectTemplate();
				}
			} else {
				if (value !== mdValue) {
					editor.commands.setContent(
						preserveBreaks
							? value
							: marked.parse(value.replaceAll(`\n<br/>`, `<br/>`), {
									breaks: false
								})
					);

					selectTemplate();
				}
			}
		}
	};
</script>

<svelte:window
	on:scroll|capture={(event) => {
		const target = event.target;
		if (element && target instanceof Node && (target.contains(element) || element.contains(target)))
			formattingDismissed = true;
	}}
/>

{#if richText && showFormattingToolbar}
	<div
		bind:this={bubbleMenuElement}
		hidden={formattingDismissed}
		id="bubble-menu"
		class="p-0"
		style="visibility: hidden; opacity: 0; position: absolute; z-index: 9999;"
	>
		<FormattingButtons {editor} {onComment} />
	</div>

	<div
		bind:this={floatingMenuElement}
		hidden={formattingDismissed}
		id="floating-menu"
		class="p-0"
		style="visibility: hidden; opacity: 0; position: absolute; z-index: 9999;"
	>
		<FormattingButtons {editor} />
	</div>
{/if}

<div
	bind:this={element}
	dir="auto"
	class="relative w-full min-w-full {className} {!editable ? 'cursor-not-allowed' : ''}"
/>

{#if dragHandle && editor && editable}
	<BlockHandle {editor} />
{/if}
