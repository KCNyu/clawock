---
layout: default
title: 每日盘前简报与周复盘
description: clawock 的全部历史每日深度简报与周复盘：每个工作日 08:03 HKT 的港股 + 美股盘前判断，未生成的日期也列出。
---

# Briefs

<p class="page-lead">每个交易日盘前的港股与美股深度简报，以及每周日复盘；未生成的日期同样公开保留。</p>

## Daily Deep Brief

<p class="section-meta">每个工作日 08:03 HKT · 新的在前 · 未生成日期保留占位</p>

<ul class="brief-list">
{% assign briefs = site.pages | where_exp: "p", "p.path contains 'memory/'" | where_exp: "p", "p.path contains '-pre-open'" %}
{% for d in site.data.daily_briefs %}
  {% assign hit = false %}
  {% for p in briefs %}{% if p.path == d.path %}{% assign hit = p %}{% endif %}{% endfor %}
  <li>
    {% if hit %}<a href="{{ hit.url | relative_url }}"><span class="brief-date">{{ d.date }}</span><span class="brief-meta-right"><span class="brief-status">已发布</span><span class="brief-arrow" aria-hidden="true">→</span></span></a>
    {% else %}<span class="brief-missing" title="当天的简报没有生成"><span class="brief-date">{{ d.date }}</span><span class="brief-status is-missing">未生成</span></span>{% endif %}
  </li>
{% endfor %}
</ul>

## Weekly Reviews

<p class="section-meta">每周日 22:00 HKT · MiniMax-M3.1-Flash · 生成失败时发布经校验的数据简报</p>

<ul class="brief-list">
{% assign weeklies = site.pages | where_exp: "p", "p.path contains 'memory/weekly/'" %}
{% for w in site.data.weekly_reviews %}
  {% assign hit = false %}
  {% for p in weeklies %}{% if p.path == w.path %}{% assign hit = p %}{% endif %}{% endfor %}
  <li>
    {% if hit %}<a href="{{ hit.url | relative_url }}"><span class="brief-date">{{ w.week }}</span><span class="brief-meta-right"><span class="brief-status">已发布</span><span class="brief-arrow" aria-hidden="true">→</span></span></a>
    {% if hit.paired_week %}<a lang="en" href="{{ hit.url | replace: '.html', '-en.html' | relative_url }}">{{ w.week }} English summary</a>{% endif %}
    {% else %}<span class="brief-missing" title="该周的排程跑失败，未生成"><span class="brief-date">{{ w.week }}</span><span class="brief-status is-missing">未生成</span></span>{% endif %}
  </li>
{% endfor %}
</ul>
