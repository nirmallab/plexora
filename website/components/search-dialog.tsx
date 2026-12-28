'use client';
import {
  SearchDialog,
  SearchDialogClose,
  SearchDialogContent,
  SearchDialogHeader,
  SearchDialogIcon,
  SearchDialogInput,
  SearchDialogList,
  SearchDialogOverlay,
  type SharedProps,
} from 'fumadocs-ui/components/dialog/search';
import { useDocsSearch } from 'fumadocs-core/search/client';
import { staticClient } from 'fumadocs-core/search/client/orama-static';
import { useEffect } from 'react';
import { count } from '@/lib/count';
import { searchApiPath } from '@/lib/site';

// The static index is written to out/api/search by `next build`. `from` must
// carry basePath explicitly: the library default only knows Vite's BASE_URL,
// so without it every search on GitHub Pages would 404 silently.
export default function PlexoraSearchDialog(props: SharedProps) {
  const { search, setSearch, query } = useDocsSearch({
    client: staticClient({ from: searchApiPath }),
  });

  // Whether a search found anything, once typing has stopped; never the words.
  const found = Array.isArray(query.data) ? query.data.length > 0 : null;
  useEffect(() => {
    if (!search.trim() || query.isLoading || found === null) return;
    const timer = setTimeout(() => count('search', found ? 'found' : 'nothing'), 2000);
    return () => clearTimeout(timer);
  }, [search, query.isLoading, found]);

  return (
    <SearchDialog search={search} onSearchChange={setSearch} isLoading={query.isLoading} {...props}>
      <SearchDialogOverlay />
      <SearchDialogContent>
        <SearchDialogHeader>
          <SearchDialogIcon />
          <SearchDialogInput />
          <SearchDialogClose />
        </SearchDialogHeader>
        <SearchDialogList items={query.data !== 'empty' ? query.data : null} />
      </SearchDialogContent>
    </SearchDialog>
  );
}
