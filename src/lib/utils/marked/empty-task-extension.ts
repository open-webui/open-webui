import { Tokenizer, type Tokens } from 'marked';

// GFM wants text after "[ ]"; keep an empty task a checkbox so editors round-trip it.
const toTask = (item: Tokens.ListItem) => {
	const marker = /^\[([ xX])\]\s*$/.exec(item.tokens[0]?.raw ?? '');
	if (item.task || !marker) return;
	item.task = true;
	item.checked = marker[1] !== ' ';
	item.tokens[0] = { type: 'checkbox', raw: marker[0], checked: item.checked };
};

export const emptyTaskExtension = {
	tokenizer: {
		list(this: Tokenizer, src: string) {
			const list = Tokenizer.prototype.list.call(this, src);
			list?.items.forEach(toTask);
			return list ?? false;
		}
	}
};
