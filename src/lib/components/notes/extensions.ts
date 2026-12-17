import type { Readable } from 'svelte/store';

import BlockId from '$lib/components/common/RichTextInput/BlockId';
import Callout from '$lib/components/common/RichTextInput/Callout';
import {
	FootnoteDefinition,
	FootnoteReference
} from '$lib/components/common/RichTextInput/Footnote';
import { MathBlock, MathInline } from '$lib/components/common/RichTextInput/Math';
import NoteEmbed from '$lib/components/common/RichTextInput/NoteEmbed';
import { NoteLink } from '$lib/components/common/RichTextInput/NoteLink';
import type { NoteDirectory, NoteTarget } from './links';

/**
 * The blocks and marks only notes have. Every editor of a note needs all of them, with RichTextInput's link, image and
 * attachments: in shared editing, an editor deletes what it doesn't know for everyone.
 */
export const getNoteContentExtensions = ({
	directory,
	currentNoteId,
	i18n,
	onOpen,
	onPreview = () => {}
}: {
	directory: NoteDirectory;
	currentNoteId: () => string;
	i18n: Readable<unknown>;
	onOpen: (target: NoteTarget, event?: MouseEvent | KeyboardEvent) => void;
	onPreview?: (target: NoteTarget, element: HTMLElement) => void;
}) => [
	BlockId,
	NoteLink.configure({ directory, currentNoteId, onOpen, onPreview }),
	NoteEmbed.configure({ directory, currentNoteId }),
	Callout.configure({ context: new Map([['i18n', i18n]]) }),
	MathInline,
	MathBlock,
	FootnoteReference,
	FootnoteDefinition
];
