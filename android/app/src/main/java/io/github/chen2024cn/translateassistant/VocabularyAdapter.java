package io.github.chen2024cn.translateassistant;

import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.DiffUtil;
import androidx.recyclerview.widget.ListAdapter;
import androidx.recyclerview.widget.RecyclerView;

import java.time.LocalDate;
import java.util.function.Consumer;

import io.github.chen2024cn.translateassistant.data.Timestamps;
import io.github.chen2024cn.translateassistant.data.VocabularyEntry;
import io.github.chen2024cn.translateassistant.data.WordDisplay;

/**
 * ListAdapter + DiffUtil: 搜索、删除、导入后只刷新变了的行, 不像 notifyDataSetChanged
 * 那样整表重绑(词多时会掉帧, 也会丢失滚动位置)。比较在后台线程做。
 */
class VocabularyAdapter extends ListAdapter<VocabularyEntry, VocabularyAdapter.Holder> {
    private static final DiffUtil.ItemCallback<VocabularyEntry> DIFF = new DiffUtil.ItemCallback<VocabularyEntry>() {
        @Override
        public boolean areItemsTheSame(@NonNull VocabularyEntry a, @NonNull VocabularyEntry b) {
            return a.wordKey.equals(b.wordKey);
        }

        @Override
        public boolean areContentsTheSame(@NonNull VocabularyEntry a, @NonNull VocabularyEntry b) {
            return a.word.equals(b.word) && a.meaning.equals(b.meaning) && a.createdAt.equals(b.createdAt);
        }
    };

    private final Consumer<VocabularyEntry> onClick;
    private final int year = LocalDate.now().getYear();

    VocabularyAdapter(Consumer<VocabularyEntry> onClick) {
        super(DIFF);
        this.onClick = onClick;
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_word, parent, false);
        return new Holder(view);
    }

    @Override
    public void onBindViewHolder(@NonNull Holder holder, int position) {
        VocabularyEntry entry = getItem(position);
        WordDisplay shown = WordDisplay.of(entry.word, entry.meaning);
        holder.word.setText(shown.headword);
        // 列表只占一行: 多词性释义把换行压成分号, 详情页再完整显示
        holder.meaning.setText(shown.gloss.replace('\n', ' ').replaceAll("\\s{2,}", " "));
        holder.date.setText(Timestamps.shortDate(entry.createdAt, year));
        holder.itemView.setOnClickListener(v -> onClick.accept(entry));
    }

    static final class Holder extends RecyclerView.ViewHolder {
        final TextView word;
        final TextView meaning;
        final TextView date;

        Holder(View view) {
            super(view);
            word = view.findViewById(R.id.word);
            meaning = view.findViewById(R.id.meaning);
            date = view.findViewById(R.id.date);
        }
    }
}
