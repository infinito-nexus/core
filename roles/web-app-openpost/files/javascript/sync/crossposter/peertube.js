"use strict";

const PAGE_SIZE = 100;
const MAX_ITEMS = 20;
const PUBLIC = 1;
const PUBLISHED = 1;
const VISIBILITY = { 1: "public", 2: "unlisted", 3: "private", 4: "internal" };
const WITHHELD = [401, 403];

const time = (video) => video.publishedAt || "";
const byTime = (left, right) => (time(left) < time(right) ? -1 : Number(time(left) > time(right)));
const address = (file) => file.fileDownloadUrl || file.fileUrl;
const height = (file) => file.resolution?.id || 0;

function bestFile({ files, streamingPlaylists }) {
  const all = [files, ...(streamingPlaylists ?? []).map((playlist) => playlist.files)].flatMap((list) => list ?? []);
  const [first, ...others] = all.filter(address);
  if (!first) {
    return [];
  }
  const best = others.reduce((chosen, file) => (height(file) > height(chosen) ? file : chosen), first);
  return [{ url: address(best), mime: "video/mp4", description: "", size: best.size || 0 }];
}

const publishedPublic = ({ privacy, state }) => privacy?.id === PUBLIC && (state?.id || PUBLISHED) === PUBLISHED;

/**
 * @param {object} video as the list of its channel describes it
 * @param {object} detail as its own page describes it
 * @returns {object} the video in the form the queue keeps
 */
const parseVideo = (video, detail) => ({
  uri: video.url,
  url: video.url,
  platform: "peertube",
  text: detail.description || video.description || "",
  visibility: VISIBILITY[video.privacy?.id] ?? "",
  tags: detail.tags ?? [],
  media: bestFile(detail),
  in_reply_to: "",
  reblog: false,
  spoiler: "",
  application: "",
  title: video.name || "",
  cursor: time(video),
});

/**
 * @param {{base_url: string, account: string}} source a channel of PeerTube, read without a token because a token expires
 * @param {{request: Function}} helpers
 */
function peertube({ base_url, account }, { request }) {
  const get = async (path) => (await request(`${base_url}/api/v1/${path}`)).json;
  const page = async (start) => {
    const query = new URLSearchParams({ sort: "-publishedAt", count: PAGE_SIZE, start });
    return (await get(`video-channels/${account}/videos?${query}`)).data ?? [];
  };

  return {
    headers: {},

    async newestCursor() {
      const [newest] = await page(0);
      return newest ? time(newest) : "";
    },

    /** @returns {Promise<object>} the item as it is now; one that is no longer shown to everybody has no visibility a route takes */
    async refresh(item) {
      try {
        const video = await get(`videos/${item.uri.split("/").at(-1)}`);
        return parseVideo(video, video);
      } catch (error) {
        if (!WITHHELD.includes(error.status)) {
          throw error;
        }
        return { ...item, visibility: "" };
      }
    },

    /**
     * @param {string} cursor the moment of the last video that was passed on
     * @returns {Promise<object[]>} the oldest videos after it, and with the last of them all of the same moment, which the
     *   next cursor would leave behind
     */
    async fetch(cursor) {
      const fresh = [];
      let more = true;
      for (let start = 0; more; start += PAGE_SIZE) {
        const found = await page(start);
        const newer = found.filter((video) => time(video) > cursor);
        fresh.push(...newer);
        more = newer.length === PAGE_SIZE;
      }
      const open = fresh.filter(publishedPublic).sort(byTime);
      const last = open[MAX_ITEMS - 1];
      const waiting = last ? open.filter((video) => time(video) <= time(last)) : open;
      const items = [];
      for (const video of waiting) {
        items.push(parseVideo(video, await get(`videos/${video.uuid}`)));
      }
      return items;
    },
  };
}

module.exports = { parseVideo, peertube, publishedPublic };
