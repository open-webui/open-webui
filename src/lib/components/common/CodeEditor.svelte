<script lang="ts">
	import '$lib/utils/codemirror';

	import { basicSetup, EditorView } from 'codemirror';
	import { keymap, placeholder } from '@codemirror/view';
	import { Compartment, EditorState } from '@codemirror/state';

	import { acceptCompletion } from '@codemirror/autocomplete';
	import { indentWithTab } from '@codemirror/commands';

	import { indentUnit } from '@codemirror/language';
	import { languages } from '@codemirror/language-data';

	import { oneDark } from '@codemirror/theme-one-dark';

	import type { Diagnostic } from '@astral-sh/ruff-wasm-web';

	import { onMount, createEventDispatcher, getContext, tick } from 'svelte';

	import { toast } from 'svelte-sonner';

	const dispatch = createEventDispatcher();
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let boilerplate = '';
	export let value = '';
	export let className = 'text-sm';
	export let readOnly = false;

	export let onSave = () => {};
	export let onChange: (value: string) => void = () => {};

	let _value = '';

	$: if (value !== undefined) {
		updateValue();
	}

	const updateValue = () => {
		if (_value !== value) {
			const changes = findChanges(_value, value);
			_value = value;

			if (codeEditor && changes.length > 0) {
				codeEditor.dispatch({ changes });
			}
		}
	};

	/**
	 * Finds multiple diffs in two strings and generates minimal change edits.
	 */
	function findChanges(oldStr: string, newStr: string) {
		// Find the start of the difference
		let start = 0;
		while (start < oldStr.length && start < newStr.length && oldStr[start] === newStr[start]) {
			start++;
		}
		// If equal, nothing to change
		if (oldStr === newStr) return [];
		// Find the end of the difference by comparing backwards
		let endOld = oldStr.length,
			endNew = newStr.length;
		while (endOld > start && endNew > start && oldStr[endOld - 1] === newStr[endNew - 1]) {
			endOld--;
			endNew--;
		}
		return [
			{
				from: start,
				to: endOld,
				insert: newStr.slice(start, endNew)
			}
		];
	}

	export let id = '';
	export let lang = '';
	export let ariaLabel = '';

	let codeEditor: EditorView | null = null;
	let codeEditorContainerElement: HTMLDivElement | undefined = undefined;

	export const focus = () => {
		codeEditor?.focus();
	};

	let isDarkMode = false;
	let editorTheme = new Compartment();
	let editorLanguage = new Compartment();
	const editorPlaceholder = new Compartment();
	const editorReadOnly = new Compartment();
	$: if (codeEditor) {
		codeEditor.dispatch({
			effects: editorReadOnly.reconfigure([
				EditorState.readOnly.of(readOnly),
				EditorView.editable.of(!readOnly)
			])
		});
	}
	$: if (codeEditor) {
		codeEditor.dispatch({
			effects: editorPlaceholder.reconfigure(
				readOnly ? [] : placeholder($i18n.t('Enter your code here...'))
			)
		});
	}

	const getLang = async () => {
		const language = languages.find((l) => l.alias.includes(lang));
		return await language?.load();
	};

	const formatPythonCode = async (code: string) => {
		const [{ default: init, Workspace, PositionEncoding }, wasm] = await Promise.all([
			import('@astral-sh/ruff-wasm-web'),
			import('@astral-sh/ruff-wasm-web/ruff_wasm_bg.wasm?url')
		]);
		await init({ module_or_path: wasm.default });

		const workspace = new Workspace(Workspace.defaultSettings(), PositionEncoding.Utf16);
		try {
			return { code: workspace.format(code) };
		} catch (error) {
			// Ruff's own message only gives a byte range
			const syntaxError = workspace
				.check(code)
				.find((diagnostic: Diagnostic) => diagnostic.code === 'invalid-syntax');
			throw syntaxError
				? `${syntaxError.message} at line ${syntaxError.start_location.row}, column ${syntaxError.start_location.column}`
				: error;
		}
	};

	export const formatPythonCodeHandler = async () => {
		if (readOnly) return false;
		if (codeEditor) {
			const res = await formatPythonCode(_value).catch((error) => {
				toast.error(`${error}`);
				return null;
			});
			if (!readOnly && res && typeof res.code === 'string') {
				const formattedCode = res.code;
				codeEditor.dispatch({
					changes: [{ from: 0, to: codeEditor.state.doc.length, insert: formattedCode }]
				});

				_value = formattedCode;
				if (!readOnly) onChange(_value);
				await tick();

				toast.success($i18n.t('Code formatted successfully'));
				return true;
			}
			return false;
		}
		return false;
	};

	let extensions = [
		basicSetup,
		EditorView.contentAttributes.of({ tabindex: '0' }),
		EditorView.contentAttributes.of(ariaLabel ? { 'aria-label': ariaLabel } : {}),
		keymap.of([{ key: 'Tab', run: acceptCompletion }, indentWithTab]),
		indentUnit.of('    '),
		editorPlaceholder.of([]),
		editorReadOnly.of([EditorState.readOnly.of(readOnly), EditorView.editable.of(!readOnly)]),
		EditorView.updateListener.of((e) => {
			if (e.docChanged) {
				_value = e.state.doc.toString();
				if (!readOnly) onChange(_value);
			}
		}),
		editorTheme.of([]),
		editorLanguage.of([])
	];

	$: if (lang) {
		setLanguage();
	}

	const setLanguage = async () => {
		const language = await getLang();
		if (language && codeEditor) {
			codeEditor.dispatch({
				effects: editorLanguage.reconfigure(language)
			});
		}
	};

	onMount(() => {
		if (value === '' && !readOnly) {
			value = boilerplate;
		}

		_value = value;

		// Match the page theme; surprise floodlights are not an editor feature.
		isDarkMode = document.documentElement.classList.contains('dark');

		// Assemble the editor with the configured language and extensions.
		codeEditor = new EditorView({
			state: EditorState.create({
				doc: _value,
				extensions: extensions
			}),
			parent: codeEditorContainerElement
		});

		if (isDarkMode) {
			codeEditor.dispatch({
				effects: editorTheme.reconfigure(oneDark)
			});
		}

		// listen to html class changes this should fire only when dark mode is toggled
		const observer = new MutationObserver((mutations) => {
			mutations.forEach((mutation) => {
				if (mutation.type === 'attributes' && mutation.attributeName === 'class') {
					const _isDarkMode = document.documentElement.classList.contains('dark');

					if (_isDarkMode !== isDarkMode) {
						isDarkMode = _isDarkMode;
						if (_isDarkMode) {
							codeEditor.dispatch({
								effects: editorTheme.reconfigure(oneDark)
							});
						} else {
							codeEditor.dispatch({
								effects: editorTheme.reconfigure()
							});
						}
					}
				}
			});
		});

		observer.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['class']
		});

		const keydownHandler = async (e) => {
			if (!codeEditor?.hasFocus) return;
			if ((e.ctrlKey || e.metaKey) && e.key === 's') {
				e.preventDefault();

				if (!readOnly) onSave();
			}

			// Format Python code when Ctrl + Shift + F is pressed (the formatter is Ruff)
			if (
				(lang.toLowerCase() === 'python' || lang.toLowerCase() === 'py') &&
				(e.ctrlKey || e.metaKey) &&
				e.shiftKey &&
				e.key.toLowerCase() === 'f'
			) {
				e.preventDefault();
				await formatPythonCodeHandler();
			}
		};

		document.addEventListener('keydown', keydownHandler);

		return () => {
			observer.disconnect();
			document.removeEventListener('keydown', keydownHandler);
			// Must destroy EditorView so CodeMirror releases internal DOMObserver and DOM refs
			if (codeEditor) {
				codeEditor.destroy();
				codeEditor = null;
			}
		};
	});
</script>

<div
	bind:this={codeEditorContainerElement}
	id="code-textarea-{id}"
	class="{className} h-full w-full min-w-0 overflow-hidden"
/>
