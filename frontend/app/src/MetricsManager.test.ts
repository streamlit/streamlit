/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

// Disable Typescript checking, since mm.track has private scope
// @ts-nocheck

import {
  type MetricsEvent,
  mockSessionInfo,
  mockSessionInfoProps,
  type SessionInfo,
  setCookie,
} from "@streamlit/lib"
import { PageProfile } from "@streamlit/protobuf"

import {
  DEFAULT_METRICS_CONFIG,
  LEGACY_METRICS_CONFIG_CACHE_KEY,
  MAX_CONTEXT_TITLE_LENGTH,
  MAX_CONTEXT_URL_LENGTH,
  METRICS_CONFIG_CACHE_KEY,
  METRICS_CONFIG_TTL_MS,
  MetricsManager,
  parseMetricsDestinations,
} from "./MetricsManager"

const getMetricsManager = (
  sessionInfo?: SessionInfo,
  metricsConfig: string = DEFAULT_METRICS_CONFIG,
  mockRequestDefaultMetricsConfig = true
): MetricsManager => {
  const mm = new MetricsManager(sessionInfo ?? mockSessionInfo())
  if (mockRequestDefaultMetricsConfig) {
    mm.requestDefaultMetricsConfig = vi.fn()
  }
  mm.setMetricsConfig(metricsConfig)
  mm.track = vi.fn()
  mm.identify = vi.fn()
  mm.postMessageEvent = vi.fn()
  return mm
}

const originalWebdriver = window.navigator.webdriver

// Mock fetch for our metrics config request
global.fetch = vi.fn(() =>
  Promise.resolve({
    ok: true,
    json: () =>
      Promise.resolve({ url: "https://data.streamlit.io/metrics.json" }),
  })
)

// Mock AbortSignal, otherwise TypeError timeout is not a function
global.AbortSignal = {
  timeout: vi.fn(),
}

const DEFAULT_EVENT_DATA = {
  reportHash: "Not initialized",
  dev: false,
  source: "browser",
  streamlitVersion: "mockStreamlitVersion",
  isHello: false,
  machineIdV3: "mockInstallationIdV3",
  machineIdV4: "mockInstallationIdV4",
  contextPageUrl: window.location.href,
  contextPageTitle: document.title,
  contextPagePath: window.location.pathname,
  contextPageReferrer: document.referrer,
  // eslint-disable-next-line @typescript-eslint/prefer-nullish-coalescing -- blank userLanguage falls through to language
  contextLocale: window.navigator.userLanguage || window.navigator.language,
  contextUserAgent: window.navigator.userAgent,
}

const UPDATE_EVENT_DATA = {
  ...DEFAULT_EVENT_DATA,
  reportHash: "mockAppHash",
}

// Checks generic metric event fields
const checkDefaultEventData = (
  generatedProto: MetricsEvent,
  afterUpdateReport = true
): void => {
  const expectedData = afterUpdateReport
    ? UPDATE_EVENT_DATA
    : DEFAULT_EVENT_DATA
  // Check general metrics fields
  expect(generatedProto.anonymousId).toHaveLength(36)
  expect(generatedProto.reportHash).toEqual(expectedData.reportHash)
  expect(generatedProto.dev).toEqual(expectedData.dev)
  expect(generatedProto.source).toEqual(expectedData.source)
  expect(generatedProto.streamlitVersion).toEqual(
    expectedData.streamlitVersion
  )
  expect(generatedProto.isHello).toEqual(expectedData.isHello)
  expect(generatedProto.machineIdV3).toEqual(expectedData.machineIdV3)
  expect(generatedProto.machineIdV4).toEqual(expectedData.machineIdV4)
  // Context Data Fields
  expect(generatedProto.contextPageUrl).toEqual(expectedData.contextPageUrl)
  expect(generatedProto.contextPageTitle).toEqual(
    expectedData.contextPageTitle
  )
  expect(generatedProto.contextPagePath).toEqual(expectedData.contextPagePath)
  expect(generatedProto.contextPageReferrer).toEqual(
    expectedData.contextPageReferrer
  )
  expect(generatedProto.contextLocale).toEqual(expectedData.contextLocale)
  expect(generatedProto.contextUserAgent).toEqual(
    expectedData.contextUserAgent
  )
}

afterEach(() => {
  window.analytics = undefined
  window.navigator.webdriver = originalWebdriver
  window.localStorage.clear()
  setCookie("ajs_anonymous_id")
})

it("does not track while uninitialized", () => {
  const mm = getMetricsManager()

  mm.enqueue("ev1", { data1: 11 })
  mm.enqueue("ev2", { data2: 12 })
  mm.enqueue("ev3", { data3: 13 })

  expect(mm.track.mock.calls.length).toBe(0)
})

describe("initialize", () => {
  it("does not track when initialized with gatherUsageStats=false", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: false })

    mm.enqueue("ev1", { data1: 11 })
    mm.enqueue("ev2", { data2: 12 })
    mm.enqueue("ev3", { data3: 13 })

    expect(mm.track.mock.calls.length).toBe(0)
    expect(mm.actuallySendMetrics).toBe(false)
  })

  it("does not track when metrics config set to off", async () => {
    const mm = getMetricsManager(undefined, "off")
    await mm.initialize({ gatherUsageStats: true })

    mm.enqueue("ev1", { data1: 11 })
    mm.enqueue("ev2", { data2: 12 })
    mm.enqueue("ev3", { data3: 13 })

    expect(mm.track.mock.calls.length).toBe(0)
    expect(mm.actuallySendMetrics).toBe(false)
  })

  it("does not call requestDefaultMetricsConfig when metrics config set", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.requestDefaultMetricsConfig.mock.calls.length).toBe(0)
  })

  it("calls requestDefaultMetricsConfig when no metrics config received", async () => {
    const mm = getMetricsManager(undefined, "")
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.requestDefaultMetricsConfig.mock.calls.length).toBe(1)
  })

  it("attempts fetch when no metrics config received", async () => {
    // eslint-disable-next-line no-proto
    const getItemSpy = vi.spyOn(window.localStorage.__proto__, "getItem")
    try {
      const mm = getMetricsManager(undefined, "", false)
      await mm.initialize({ gatherUsageStats: true })

      // Checks for v2 cached config first
      expect(getItemSpy).toHaveBeenCalledWith(METRICS_CONFIG_CACHE_KEY)
      // Fetches if no fresh cached config
      expect(fetch.mock.calls.length).toBe(1)
      expect(fetch.mock.calls[0][0]).toEqual(DEFAULT_METRICS_CONFIG)
    } finally {
      getItemSpy.mockRestore()
    }
  })
})

describe("parseMetricsDestinations", () => {
  it("prefers urls over legacy url and removes duplicates", () => {
    expect(
      parseMetricsDestinations({
        urls: [
          "https://a.example.com",
          "https://b.example.com",
          "https://a.example.com",
        ],
        url: "https://legacy.example.com",
      })
    ).toEqual(["https://a.example.com", "https://b.example.com"])
  })

  it("falls back to legacy url when urls is empty", () => {
    expect(
      parseMetricsDestinations({ url: "https://legacy.example.com", urls: [] })
    ).toEqual(["https://legacy.example.com"])
  })

  it("ignores non-https destinations", () => {
    expect(
      parseMetricsDestinations({
        urls: ["http://insecure.example.com", "https://ok.example.com"],
      })
    ).toEqual(["https://ok.example.com"])
  })

  it("returns empty for invalid payloads", () => {
    expect(parseMetricsDestinations(null)).toEqual([])
    expect(parseMetricsDestinations({})).toEqual([])
    expect(parseMetricsDestinations({ url: "not-a-url" })).toEqual([])
  })
})

describe("metrics helpers", () => {
  // Round-trips through the wire format and converts like
  // App.handlePageProfileMsg, so field presence and int64 handling match a
  // message from the server.
  const decodedPageProfile = (
    props: PageProfile.$Properties
  ): ReturnType<typeof PageProfile.toObject> =>
    PageProfile.toObject(
      PageProfile.decode(
        PageProfile.encode(PageProfile.create(props)).finish()
      )
    )

  const PAGE_PROFILE_DATA = {
    commands: [],
    execTime: 50,
    prepTime: 50,
    config: {},
    uncaughtException: [],
    attributions: ["streamlit_extras"],
    timezone: "('UTC', 'UTC')",
    headless: false,
    isFragmentRun: false,
    os: "Test OS",
    appId: "mockAppId",
    numPages: 1,
    sessionId: "mockSessionId",
    pythonVersion: "7.7.7",
    pageScriptHash: "mockPageScriptHash",
    activeTheme: "Use system setting",
    totalLoadTime: 100,
    browserName: "Test Browser",
    browserVersion: "1.2.3",
    deviceType: "desktop",
    serverMode: "starlette-managed",
    installedSkills: [
      "home:claude:developing-with-streamlit",
      "app:codex:finding-streamlit-skills",
    ],
    installedAgents: ["claude", "codex"],
  }
  it("buildEventProto populates expected fields - viewReport", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })
    const viewReportProto = mm.buildEventProto("viewReport")

    expect(viewReportProto.event).toEqual("viewReport")
    checkDefaultEventData(viewReportProto, false)
  })

  it("buildEventProto populates expected fields - updateReport", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })
    mm.setAppHash("mockAppHash")
    const updateReportProto = mm.buildEventProto("updateReport")

    expect(updateReportProto.event).toEqual("updateReport")
    checkDefaultEventData(updateReportProto)
  })

  it("buildEventProto populates expected fields - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })
    mm.setAppHash("mockAppHash")
    const pageProfileProto = mm.buildEventProto(
      "pageProfile",
      PAGE_PROFILE_DATA
    )

    expect(pageProfileProto.event).toEqual("pageProfile")
    checkDefaultEventData(pageProfileProto)
    // Additional Page Profile Event Fields
    expect(pageProfileProto.commands).toEqual(PAGE_PROFILE_DATA.commands)
    expect(pageProfileProto.execTime).toEqual(PAGE_PROFILE_DATA.execTime)
    expect(pageProfileProto.prepTime).toEqual(PAGE_PROFILE_DATA.prepTime)
    expect(pageProfileProto.config).toEqual(PAGE_PROFILE_DATA.config)
    expect(pageProfileProto.uncaughtException).toEqual(
      PAGE_PROFILE_DATA.uncaughtException
    )
    expect(pageProfileProto.attributions).toEqual(
      PAGE_PROFILE_DATA.attributions
    )
    expect(pageProfileProto.timezone).toEqual(PAGE_PROFILE_DATA.timezone)
    expect(pageProfileProto.headless).toEqual(PAGE_PROFILE_DATA.headless)
    expect(pageProfileProto.isFragmentRun).toEqual(
      PAGE_PROFILE_DATA.isFragmentRun
    )
    expect(pageProfileProto.os).toEqual(PAGE_PROFILE_DATA.os)
    expect(pageProfileProto.appId).toEqual(PAGE_PROFILE_DATA.appId)
    expect(pageProfileProto.numPages).toEqual(PAGE_PROFILE_DATA.numPages)
    expect(pageProfileProto.sessionId).toEqual(PAGE_PROFILE_DATA.sessionId)
    expect(pageProfileProto.pythonVersion).toEqual(
      PAGE_PROFILE_DATA.pythonVersion
    )
    expect(pageProfileProto.pageScriptHash).toEqual(
      PAGE_PROFILE_DATA.pageScriptHash
    )
    expect(pageProfileProto.activeTheme).toEqual(PAGE_PROFILE_DATA.activeTheme)
    expect(pageProfileProto.totalLoadTime).toEqual(
      PAGE_PROFILE_DATA.totalLoadTime
    )
    expect(pageProfileProto.browserName).toEqual(PAGE_PROFILE_DATA.browserName)
    expect(pageProfileProto.browserVersion).toEqual(
      PAGE_PROFILE_DATA.browserVersion
    )
    expect(pageProfileProto.deviceType).toEqual(PAGE_PROFILE_DATA.deviceType)
    expect(pageProfileProto.serverMode).toEqual(PAGE_PROFILE_DATA.serverMode)
    expect(pageProfileProto.installedSkills).toEqual(
      PAGE_PROFILE_DATA.installedSkills
    )
    expect(pageProfileProto.installedAgents).toEqual(
      PAGE_PROFILE_DATA.installedAgents
    )
  })

  it("buildEventProto forwards agentApiUsage through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const withUsage = mm
      .buildEventProto(
        "pageProfile",
        decodedPageProfile({
          agentApiUsage: {
            instanceId: "0123abcd",
            httpInteractions: 3,
            sessions: 1,
          },
        })
      )
      .toJSON()
    const withoutUsage = mm
      .buildEventProto("pageProfile", decodedPageProfile({ execTime: 5 }))
      .toJSON()

    // The event's JSON carries each int64 as a decimal string and omits zero
    // counts, such as mcpInteractions here.
    expect(withUsage.agentApiUsage).toStrictEqual({
      instanceId: "0123abcd",
      httpInteractions: "3",
      sessions: "1",
    })
    expect(withoutUsage).not.toHaveProperty("agentApiUsage")
  })

  it("buildEventProto forwards cacheUsage and serverUptimeSeconds through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const withUsage = mm
      .buildEventProto(
        "pageProfile",
        decodedPageProfile({
          serverUptimeSeconds: 12,
          cacheUsage: {
            cacheData: {
              hits: 2,
              misses: 3,
              computeTime: 1500,
              longestComputeTime: 900,
              overheadTime: 40,
              expiredMisses: 1,
              evictedMisses: 1,
              evictedMissComputeTime: 500,
              expiredMissComputeTimeByStaleness: [700, 0, 0, 0, 0],
            },
            time: 1540,
          },
        })
      )
      .toJSON()
    const withoutUsage = mm
      .buildEventProto("pageProfile", decodedPageProfile({ execTime: 5 }))
      .toJSON()
    const atServerStart = mm
      .buildEventProto(
        "pageProfile",
        decodedPageProfile({ serverUptimeSeconds: 0 })
      )
      .toJSON()

    // Unset cache types and zero values are left out, except inside repeated
    // fields, where each position is a staleness bucket.
    expect(withUsage.cacheUsage).toStrictEqual({
      cacheData: {
        hits: "2",
        misses: "3",
        computeTime: "1500",
        longestComputeTime: "900",
        overheadTime: "40",
        expiredMisses: "1",
        evictedMisses: "1",
        evictedMissComputeTime: "500",
        expiredMissComputeTimeByStaleness: ["700", "0", "0", "0", "0"],
      },
      time: "1540",
    })
    expect(withUsage.serverUptimeSeconds).toBe("12")
    expect(withoutUsage).not.toHaveProperty("cacheUsage")
    expect(withoutUsage).not.toHaveProperty("serverUptimeSeconds")
    // The field is optional, so an uptime of 0 is still sent.
    expect(atServerStart.serverUptimeSeconds).toBe("0")
  })

  it("buildEventProto forwards parallelFragmentUsage through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const withUsage = mm
      .buildEventProto(
        "pageProfile",
        decodedPageProfile({
          parallelFragmentUsage: {
            runs: [
              {
                startTime: 10,
                execTime: 900,
                cacheTime: 600,
                longestQueryTime: 250,
                fragmentId: "frag-a",
              },
            ],
            overflow: { queryTime: 200, longestQueryTime: 80 },
            runCount: 1,
            cacheUsage: {
              cacheData: { misses: 1, longestComputeTime: 500 },
              time: 600,
            },
            waitTime: 700,
            mainCacheDataLongestComputeTime: 300,
            mainCacheResourceLongestComputeTime: 40,
            mainLongestQueryTime: 120,
          },
        })
      )
      .toJSON()
    const withoutUsage = mm
      .buildEventProto("pageProfile", decodedPageProfile({ execTime: 5 }))
      .toJSON()

    expect(withUsage.parallelFragmentUsage).toStrictEqual({
      runs: [
        {
          startTime: "10",
          execTime: "900",
          cacheTime: "600",
          longestQueryTime: "250",
          fragmentId: "frag-a",
        },
      ],
      overflow: { queryTime: "200", longestQueryTime: "80" },
      runCount: "1",
      cacheUsage: {
        cacheData: { misses: "1", longestComputeTime: "500" },
        time: "600",
      },
      waitTime: "700",
      mainCacheDataLongestComputeTime: "300",
      mainCacheResourceLongestComputeTime: "40",
      mainLongestQueryTime: "120",
    })
    expect(withoutUsage).not.toHaveProperty("parallelFragmentUsage")
  })

  it("buildEventProto forwards fragmentRerun through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const fragmentRun = mm
      .buildEventProto(
        "pageProfile",
        decodedPageProfile({
          isFragmentRun: true,
          fragmentRerun: { fragmentIds: ["frag-a", "frag-b"], dropped: 3 },
        })
      )
      .toJSON()

    expect(fragmentRun.fragmentRerun).toStrictEqual({
      fragmentIds: ["frag-a", "frag-b"],
      dropped: "3",
    })
  })

  it("buildEventProto forwards CPU times through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const withCpuTimes = mm
      .buildEventProto(
        "pageProfile",
        decodedPageProfile({
          scriptCpuTime: 1500,
          commandCpuTime: 0,
          parallelFragmentCpuTime: 700,
          processCpuTime: 2500,
          parallelFragmentUsage: {
            runs: [{ execTime: 900, cpuTime: 700 }],
            runCount: 1,
          },
        })
      )
      .toJSON()
    const withoutCpuTimes = mm
      .buildEventProto("pageProfile", decodedPageProfile({ execTime: 5 }))
      .toJSON()

    // The fields are optional, so a CPU time of 0 is still sent.
    expect(withCpuTimes).toMatchObject({
      scriptCpuTime: "1500",
      commandCpuTime: "0",
      parallelFragmentCpuTime: "700",
      processCpuTime: "2500",
    })
    expect(withCpuTimes.parallelFragmentUsage.runs).toStrictEqual([
      { execTime: "900", cpuTime: "700" },
    ])
    expect(withoutCpuTimes).not.toHaveProperty("scriptCpuTime")
    expect(withoutCpuTimes).not.toHaveProperty("commandCpuTime")
    expect(withoutCpuTimes).not.toHaveProperty("parallelFragmentCpuTime")
    expect(withoutCpuTimes).not.toHaveProperty("processCpuTime")
  })

  it("buildEventProto forwards queryUsage through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const withUsage = mm
      .buildEventProto(
        "pageProfile",
        decodedPageProfile({
          queryUsage: {
            queries: 3,
            time: 3000,
            timeInCache: 2500,
            timeInCommands: 500,
            longestTime: 1800,
          },
        })
      )
      .toJSON()
    const withoutUsage = mm
      .buildEventProto("pageProfile", decodedPageProfile({ execTime: 5 }))
      .toJSON()

    // Zero values are left out.
    expect(withUsage.queryUsage).toStrictEqual({
      queries: "3",
      time: "3000",
      timeInCache: "2500",
      timeInCommands: "500",
      longestTime: "1800",
    })
    expect(withoutUsage).not.toHaveProperty("queryUsage")
  })

  const pageProfileWithSnowflakeQueries = (): ReturnType<
    typeof PageProfile.toObject
  > =>
    decodedPageProfile({
      execTime: 5,
      snowflakeQueries: {
        queries: [
          {
            queryId: "01b2c3d4-0000-1111-0000-000000000001",
            inCache: true,
            appFrames: [{ fileHash: "0123456789ab", line: 12 }],
          },
        ],
        dropped: 2,
      },
    })

  it("buildEventProto forwards snowflakeQueries for postMessage - pageProfile", async () => {
    const mm = getMetricsManager(undefined, "postMessage")
    await mm.initialize({ gatherUsageStats: true })

    const event = mm
      .buildEventProto("pageProfile", pageProfileWithSnowflakeQueries())
      .toJSON()

    expect(event.snowflakeQueries).toStrictEqual({
      queries: [
        {
          queryId: "01b2c3d4-0000-1111-0000-000000000001",
          inCache: true,
          appFrames: [{ fileHash: "0123456789ab", line: 12 }],
        },
      ],
      dropped: "2",
    })
  })

  it.each(["", "https://metrics.example.com/events"])(
    "buildEventProto drops snowflakeQueries for HTTP destinations - metricsUrl %s",
    async metricsUrl => {
      const mm = getMetricsManager(undefined, metricsUrl)
      await mm.initialize({ gatherUsageStats: true })

      const event = mm
        .buildEventProto("pageProfile", pageProfileWithSnowflakeQueries())
        .toJSON()

      expect(event.execTime).toBe("5")
      expect(event).not.toHaveProperty("snowflakeQueries")
    }
  )

  it("buildEventProto forwards arrowBytes and receivedMessages through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const withData = mm
      .buildEventProto("pageProfile", {
        ...decodedPageProfile({ arrowBytes: 5_000 }),
        receivedMessages: {
          bytes: 6_000,
          cachedBytes: 3_000,
        },
      })
      .toJSON()
    const withoutData = mm
      .buildEventProto("pageProfile", decodedPageProfile({ arrowBytes: 0 }))
      .toJSON()

    expect(withData.arrowBytes).toBe("5000")
    expect(withData.receivedMessages).toStrictEqual({
      bytes: "6000",
      cachedBytes: "3000",
    })
    // The field is optional, so a run without data still sends 0.
    expect(withoutData.arrowBytes).toBe("0")
    expect(withoutData).not.toHaveProperty("receivedMessages")
  })

  it("buildEventProto forwards the embed state through toJSON - pageProfile", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    const event = mm
      .buildEventProto("pageProfile", {
        ...decodedPageProfile({ execTime: 5 }),
        isEmbed: true,
        embedOptions: ["dark_theme", "show_padding"],
        isOembed: true,
        pageUrlLength: 2500,
      })
      .toJSON()

    expect(event).toMatchObject({
      isEmbed: true,
      embedOptions: ["dark_theme", "show_padding"],
      isOembed: true,
      // int64 fields are encoded as decimal strings in the event JSON.
      pageUrlLength: "2500",
    })
  })

  it("buildEventProto populates expected fields - menuClick", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })
    mm.setAppHash("mockAppHash")
    const menuClickProto = mm.buildEventProto("menuClick", {
      label: "mockLabel",
    })
    expect(menuClickProto.event).toEqual("menuClick")
    checkDefaultEventData(menuClickProto)
    // Additional Menu Click Event Fields
    expect(menuClickProto.label).toEqual("mockLabel")
    // surface is left empty when not provided.
    expect(menuClickProto.surface).toEqual("")
  })

  it("buildEventProto sets the surface dimension when provided - menuClick", async () => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })
    mm.setAppHash("mockAppHash")
    const menuClickProto = mm.buildEventProto("menuClick", {
      label: "skillsNudgeInstall",
      surface: "errorCallout",
    })
    expect(menuClickProto.label).toEqual("skillsNudgeInstall")
    expect(menuClickProto.surface).toEqual("errorCallout")
  })

  it("getAnonymousId is called on initialization, saves uuid to this.anonymousId", async () => {
    const mm = getMetricsManager()
    expect(mm.anonymousId).toBe("")
    await mm.initialize({ gatherUsageStats: true })
    expect(mm.anonymousId).toHaveLength(36)
  })

  it("getAnonymousId checks for cached anonymousId in cookie and localStorage", async () => {
    expect(window.localStorage.getItem("ajs_anonymous_id")).toBeNull()
    expect(document.cookie).not.toContain("ajs_anonymous_id")

    const setCookieSpy = vi.spyOn(document, "cookie", "set")
    const getCookieSpy = vi.spyOn(document, "cookie", "get")
    // eslint-disable-next-line no-proto
    const getItemSpy = vi.spyOn(window.localStorage.__proto__, "getItem")
    // eslint-disable-next-line no-proto
    const setItemSpy = vi.spyOn(window.localStorage.__proto__, "setItem")
    try {
      const mm = getMetricsManager()
      await mm.initialize({ gatherUsageStats: true })

      expect(getItemSpy).toHaveBeenCalledWith("ajs_anonymous_id")
      expect(getCookieSpy).toHaveBeenCalled()
      expect(setCookieSpy).toHaveBeenCalled()
      expect(setItemSpy).toHaveBeenCalled()
      expect(mm.anonymousId).toHaveLength(36)
      expect(window.localStorage.getItem("ajs_anonymous_id")).toHaveLength(36)
      expect(document.cookie).toContain("ajs_anonymous_id")
    } finally {
      getItemSpy.mockRestore()
      setItemSpy.mockRestore()
      setCookieSpy.mockRestore()
      getCookieSpy.mockRestore()
    }
  })
})

it("sends events via postMessage when config set", async () => {
  const mm = getMetricsManager(undefined, "postMessage")
  await mm.initialize({ gatherUsageStats: true })

  mm.enqueue("ev1", { data1: 11 })
  mm.enqueue("ev2", { data2: 12 })
  mm.enqueue("ev3", { data3: 13 })

  expect(mm.track.mock.calls.length).toBe(0)
  expect(mm.actuallySendMetrics).toBe(true)
  expect(mm.postMessageEvent.mock.calls.length).toBe(3)
})

it("sends the event name and data to the host in postMessage mode", async () => {
  const sendMessageToHost = vi.fn()
  const mm = getMetricsManager(undefined, "postMessage")
  // Use the real implementation, which getMetricsManager stubs by default.
  mm.postMessageEvent = MetricsManager.prototype.postMessageEvent.bind(mm)
  await mm.initialize({ gatherUsageStats: true, sendMessageToHost })
  expect(sendMessageToHost).not.toHaveBeenCalled()

  mm.enqueue("menuClick", { label: "mockLabel" })

  expect(sendMessageToHost).toHaveBeenCalledExactlyOnceWith({
    type: "METRICS_EVENT",
    eventName: "menuClick",
    data: expect.objectContaining({ event: "menuClick", label: "mockLabel" }),
  })
  expect(mm.track).not.toHaveBeenCalled()
})

it("enqueues events before initialization", async () => {
  const sessionInfo = mockSessionInfo()
  const mm = getMetricsManager(sessionInfo)

  mm.enqueue("ev1", { data1: 11 })
  mm.enqueue("ev2", { data2: 12 })
  mm.enqueue("ev3", { data3: 13 })

  expect(mm.track.mock.calls.length).toBe(0)

  await mm.initialize({ gatherUsageStats: true })

  expect(mm.track.mock.calls.length).toBe(3)
})

it("enqueues events when disconnected, then sends them when connected again", async () => {
  const sessionInfo = mockSessionInfo()
  const mm = getMetricsManager(sessionInfo)
  await mm.initialize({ gatherUsageStats: true })

  // "Disconnect" our SessionInfo. Enqueued events should not be tracked.
  sessionInfo.setCurrent(undefined)
  expect(sessionInfo.isSet).toBe(false)

  mm.enqueue("ev1", { data1: 11 })
  mm.enqueue("ev2", { data2: 12 })
  mm.enqueue("ev3", { data3: 13 })

  expect(mm.track.mock.calls.length).toBe(0)

  // Initialize the SessionInfo. The next call to enqueue should cause
  // all of our enqueued messages to get tracked.
  sessionInfo.setCurrent(mockSessionInfoProps())
  mm.enqueue("ev4", { data4: 14 })
  expect(mm.track.mock.calls.length).toBe(4)
})

it("tracks events immediately after initialized", async () => {
  const mm = getMetricsManager()
  await mm.initialize({ gatherUsageStats: true })

  expect(mm.track.mock.calls.length).toBe(0)
  mm.enqueue("ev1", { data1: 11 })
  expect(mm.track.mock.calls.length).toBe(1)
  mm.enqueue("ev2", { data2: 12 })
  expect(mm.track.mock.calls.length).toBe(2)
  mm.enqueue("ev3", { data3: 13 })
  expect(mm.track.mock.calls.length).toBe(3)
})

it("tracks host data when in an iFrame", async () => {
  const mm = getMetricsManager()
  mm.setMetadata({
    hostedAt: "S4A",
    k: "v",
  })
  await mm.initialize({ gatherUsageStats: true })
  mm.enqueue("ev1", { data1: 11 })

  const trackCall = mm.track.mock.calls[0][0]
  // Check that unexpected event data not included
  expect(trackCall.data1).not.toBeDefined()

  // Check that only expected metadata fields present (see getHostTrackingData)
  expect(trackCall.hostedAt).toEqual("S4A")
  expect(trackCall.k).not.toBeDefined()
})

it("tracks installation data", async () => {
  const sessionInfo = mockSessionInfo()
  const mm = getMetricsManager(sessionInfo)
  await mm.initialize({ gatherUsageStats: true })
  mm.enqueue("ev1", { data1: 11 })

  const trackCall = mm.track.mock.calls[0][0]
  expect(trackCall.machineIdV3).toEqual(sessionInfo.current.installationIdV3)
  expect(trackCall.machineIdV4).toEqual(sessionInfo.current.installationIdV4)
})

it("tracks server/local debug data", async () => {
  const sessionInfo = mockSessionInfo()
  const mm = getMetricsManager(sessionInfo)
  await mm.initialize({ gatherUsageStats: true })
  mm.enqueue("ev1", { data1: 11 })

  const trackCall = mm.track.mock.calls[0][0]
  expect(trackCall.serverOs).toEqual(sessionInfo.current.serverOS)
  expect(trackCall.hasDisplay).toEqual(sessionInfo.current.hasDisplay)

  // This test runs outside a browser so isWebdriver should be false.
  expect(trackCall.isWebdriver).toEqual(false)
})

it("tracks server/local debug data with mocked webdriver", async () => {
  window.navigator.webdriver = true
  const sessionInfo = mockSessionInfo()
  const mm = getMetricsManager(sessionInfo)
  await mm.initialize({ gatherUsageStats: true })
  mm.enqueue("ev1", { data1: 11 })

  const trackCall = mm.track.mock.calls[0][0]
  expect(trackCall.serverOs).toEqual(sessionInfo.current.serverOS)
  expect(trackCall.hasDisplay).toEqual(sessionInfo.current.hasDisplay)

  // This test runs outside a browser so isWebdriver should be false.
  expect(trackCall.isWebdriver).toEqual(true)
})

describe("requestDefaultMetricsConfig fallback", () => {
  const originalFetch = global.fetch

  afterEach(() => {
    global.fetch = originalFetch
  })

  it("uses fresh v2 cache without fetching", async () => {
    window.localStorage.setItem(
      METRICS_CONFIG_CACHE_KEY,
      JSON.stringify({
        urls: ["https://cached.example.com/webhook"],
        fetchedAt: Date.now(),
      })
    )
    const fetchMock = vi.fn()
    global.fetch = fetchMock as typeof fetch

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([
      "https://cached.example.com/webhook",
    ])
    expect(fetchMock).not.toHaveBeenCalled()
    expect(mm.actuallySendMetrics).toBe(true)
  })

  it("ignores the legacy cache key and fetches", async () => {
    window.localStorage.setItem(
      LEGACY_METRICS_CONFIG_CACHE_KEY,
      "https://legacy.example.com/webhook"
    )
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({ url: "https://fresh.example.com/webhook" }),
      })
    ) as typeof fetch

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([
      "https://fresh.example.com/webhook",
    ])
    expect(fetch).toHaveBeenCalled()
  })

  const mockFreshConfigFetch = (): void => {
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({ url: "https://fresh.example.com/webhook" }),
      })
    ) as typeof fetch
  }

  it.each([
    ["invalid JSON", "{not json"],
    ["a non-object value", JSON.stringify("https://cached.example.com")],
    ["null", "null"],
    ["urls that is not a list", { urls: "https://cached.example.com" }],
    [
      "a non-numeric fetchedAt",
      { urls: ["https://cached.example.com"], fetchedAt: "today" },
    ],
    [
      "only non-HTTPS urls",
      { urls: ["http://cached.example.com", 5], fetchedAt: Date.now() },
    ],
  ])("ignores a v2 cache entry with %s and refetches", async (_, entry) => {
    window.localStorage.setItem(
      METRICS_CONFIG_CACHE_KEY,
      typeof entry === "string" ? entry : JSON.stringify(entry)
    )
    mockFreshConfigFetch()

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(mm.metricsDestinations).toEqual([
      "https://fresh.example.com/webhook",
    ])
    // The unusable entry is replaced, so the next load can use the cache.
    expect(
      JSON.parse(window.localStorage.getItem(METRICS_CONFIG_CACHE_KEY)).urls
    ).toEqual(["https://fresh.example.com/webhook"])
  })

  it("uses fetched destinations without caching when localStorage is unavailable", async () => {
    const setItemSpy = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new Error("localStorage is disabled")
      })
    mockFreshConfigFetch()

    try {
      const mm = getMetricsManager(undefined, "", false)
      await mm.initialize({ gatherUsageStats: true })

      expect(mm.metricsDestinations).toEqual([
        "https://fresh.example.com/webhook",
      ])
      expect(mm.actuallySendMetrics).toBe(true)
      expect(setItemSpy).not.toHaveBeenCalledWith(
        METRICS_CONFIG_CACHE_KEY,
        expect.anything()
      )
    } finally {
      setItemSpy.mockRestore()
    }
  })

  it("refetches when v2 cache is expired and writes a new cache entry", async () => {
    window.localStorage.setItem(
      METRICS_CONFIG_CACHE_KEY,
      JSON.stringify({
        urls: ["https://stale.example.com/webhook"],
        fetchedAt: Date.now() - METRICS_CONFIG_TTL_MS - 1,
      })
    )
    window.localStorage.setItem(
      LEGACY_METRICS_CONFIG_CACHE_KEY,
      "https://legacy.example.com/webhook"
    )
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({
            urls: [
              "https://a.example.com/webhook",
              "https://b.example.com/webhook",
            ],
          }),
      })
    ) as typeof fetch

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([
      "https://a.example.com/webhook",
      "https://b.example.com/webhook",
    ])
    const cached = JSON.parse(
      window.localStorage.getItem(METRICS_CONFIG_CACHE_KEY) as string
    )
    expect(cached.urls).toEqual([
      "https://a.example.com/webhook",
      "https://b.example.com/webhook",
    ])
    expect(typeof cached.fetchedAt).toBe("number")
    expect(
      window.localStorage.getItem(LEGACY_METRICS_CONFIG_CACHE_KEY)
    ).toBeNull()
  })

  it("falls back to stale cache when fetch returns a non-OK response", async () => {
    window.localStorage.setItem(
      METRICS_CONFIG_CACHE_KEY,
      JSON.stringify({
        urls: ["https://stale.example.com/webhook"],
        fetchedAt: Date.now() - METRICS_CONFIG_TTL_MS - 1,
      })
    )
    global.fetch = vi.fn(() =>
      Promise.resolve({ ok: false, status: 500 } as Response)
    )

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([
      "https://stale.example.com/webhook",
    ])
    expect(mm.actuallySendMetrics).toBe(true)
  })

  it("falls back to stale cache when fetch rejects", async () => {
    window.localStorage.setItem(
      METRICS_CONFIG_CACHE_KEY,
      JSON.stringify({
        urls: ["https://stale.example.com/webhook"],
        fetchedAt: Date.now() - METRICS_CONFIG_TTL_MS - 1,
      })
    )
    global.fetch = vi.fn(() => Promise.reject(new Error("network down")))

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([
      "https://stale.example.com/webhook",
    ])
    expect(mm.actuallySendMetrics).toBe(true)
  })

  it("clears the v2 cache when a successful response has no destinations", async () => {
    window.localStorage.setItem(
      METRICS_CONFIG_CACHE_KEY,
      JSON.stringify({
        urls: ["https://stale.example.com/webhook"],
        fetchedAt: Date.now() - METRICS_CONFIG_TTL_MS - 1,
      })
    )
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ urls: [] }),
      })
    ) as typeof fetch

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([])
    expect(mm.actuallySendMetrics).toBe(false)
    expect(window.localStorage.getItem(METRICS_CONFIG_CACHE_KEY)).toBeNull()
  })

  it("deactivates metrics when fetch fails and no cache exists", async () => {
    global.fetch = vi.fn(() => Promise.reject(new Error("network down")))

    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([])
    expect(mm.actuallySendMetrics).toBe(false)
  })

  it("keeps parsed destinations when localStorage.setItem throws", async () => {
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        json: () =>
          Promise.resolve({ url: "https://fresh.example.com/webhook" }),
      })
    ) as typeof fetch

    const mm = getMetricsManager(undefined, "", false)
    // Stub the cache writer so the inner try/catch runs without breaking
    // localStorageAvailable()'s probe (which also uses setItem).
    mm.writeMetricsConfigCache = vi.fn(() => {
      throw new Error("QuotaExceededError")
    })
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([
      "https://fresh.example.com/webhook",
    ])
    expect(mm.actuallySendMetrics).toBe(true)
    expect(mm.writeMetricsConfigCache).toHaveBeenCalledWith({
      urls: ["https://fresh.example.com/webhook"],
      fetchedAt: expect.any(Number),
    })
  })

  it("does not overwrite a host off mode when metrics.json resolves later", async () => {
    let resolveFetch: (value: {
      ok: boolean
      json: () => Promise<{ url: string }>
    }) => void = () => {}
    global.fetch = vi.fn(
      () =>
        new Promise(resolve => {
          resolveFetch = resolve
        })
    ) as typeof fetch

    const mm = getMetricsManager(undefined, "", false)
    const initPromise = mm.initialize({ gatherUsageStats: true })
    mm.setMetricsConfig("off")
    resolveFetch({
      ok: true,
      json: () =>
        Promise.resolve({ url: "https://fetched.example.com/webhook" }),
    })
    await initPromise

    expect(mm.metricsUrl).toEqual("off")
    expect(mm.metricsDestinations).toEqual([])
    expect(mm.actuallySendMetrics).toBe(false)
  })
})

describe("setMetricsConfig host overrides", () => {
  it("leaves destinations alone when host sends an empty metricsUrl", async () => {
    window.localStorage.setItem(
      METRICS_CONFIG_CACHE_KEY,
      JSON.stringify({
        urls: ["https://cached.example.com/webhook"],
        fetchedAt: Date.now(),
      })
    )
    const mm = getMetricsManager(undefined, "", false)
    await mm.initialize({ gatherUsageStats: true })
    expect(mm.metricsDestinations).toEqual([
      "https://cached.example.com/webhook",
    ])

    // OSS host-config always sends metricsUrl: "" for "no override".
    mm.setMetricsConfig("")
    expect(mm.metricsDestinations).toEqual([
      "https://cached.example.com/webhook",
    ])
  })

  it("accepts an HTTPS host override as the sole destination", async () => {
    const mm = getMetricsManager(
      undefined,
      "https://host.example.com/webhook",
      true
    )
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([
      "https://host.example.com/webhook",
    ])
    expect(mm.actuallySendMetrics).toBe(true)
    expect(mm.requestDefaultMetricsConfig.mock.calls.length).toBe(0)
  })

  it("deactivates metrics for a non-HTTPS host override", async () => {
    const mm = getMetricsManager(
      undefined,
      "http://insecure.example.com",
      true
    )
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.metricsDestinations).toEqual([])
    expect(mm.actuallySendMetrics).toBe(false)
    expect(mm.requestDefaultMetricsConfig.mock.calls.length).toBe(0)
  })
})

describe("track", () => {
  const originalFetch = global.fetch

  afterEach(() => {
    global.fetch = originalFetch
  })

  it("posts the same event to every configured destination", async () => {
    const postFetch = vi.fn(() => Promise.resolve({ ok: true } as Response))
    global.fetch = postFetch

    const mm = getMetricsManager(
      undefined,
      "https://placeholder.example.com/webhook",
      true
    )
    // Exercise real fan-out (getMetricsManager stubs track by default).
    mm.track = MetricsManager.prototype.track.bind(mm)
    await mm.initialize({ gatherUsageStats: true })
    mm.metricsDestinations = [
      "https://a.example.com/webhook",
      "https://b.example.com/webhook",
    ]
    mm.enqueue("ev1", { data1: 11 })
    await vi.waitFor(() => {
      expect(postFetch.mock.calls.length).toBe(2)
    })

    const postUrls = postFetch.mock.calls.map(call => {
      const input = call[0]
      return typeof input === "string" ? input : input.url
    })
    expect(postUrls).toEqual([
      "https://a.example.com/webhook",
      "https://b.example.com/webhook",
    ])
  })

  it("still posts to later destinations when one URL is malformed", async () => {
    const postFetch = vi.fn(() => Promise.resolve({ ok: true } as Response))
    global.fetch = postFetch

    const mm = getMetricsManager(
      undefined,
      "https://placeholder.example.com/webhook",
      true
    )
    mm.track = MetricsManager.prototype.track.bind(mm)
    await mm.initialize({ gatherUsageStats: true })
    // https://[ passes hasHttpsScheme but throws in Request construction.
    mm.metricsDestinations = ["https://[", "https://b.example.com/webhook"]
    mm.enqueue("ev1", { data1: 11 })
    await vi.waitFor(() => {
      expect(postFetch.mock.calls.length).toBe(1)
    })

    const input = postFetch.mock.calls[0][0]
    const postedUrl = typeof input === "string" ? input : input.url
    expect(postedUrl).toEqual("https://b.example.com/webhook")
  })
})

describe("getAnonymousId reuse", () => {
  it("reuses an existing anonymousId cookie and persists it to localStorage", async () => {
    setCookie("ajs_anonymous_id", "existing-cookie-id")

    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.anonymousId).toEqual("existing-cookie-id")
    expect(window.localStorage.getItem("ajs_anonymous_id")).toEqual(
      "existing-cookie-id"
    )
  })

  it("reuses a JSON-stringified legacy anonymousId from localStorage", async () => {
    // Legacy values were JSON.stringify'd, so they include surrounding quotes.
    window.localStorage.setItem(
      "ajs_anonymous_id",
      JSON.stringify("legacy-stored-id")
    )

    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.anonymousId).toEqual("legacy-stored-id")
    expect(document.cookie).toContain("ajs_anonymous_id=legacy-stored-id")
  })

  it("falls back to the raw localStorage value when JSON.parse fails", async () => {
    // A non-JSON value triggers the catch block.
    window.localStorage.setItem("ajs_anonymous_id", "raw-stored-id")

    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })

    expect(mm.anonymousId).toEqual("raw-stored-id")
    expect(document.cookie).toContain("ajs_anonymous_id=raw-stored-id")
  })
})

describe("page context bounds", () => {
  const originalHref = window.location.href
  const originalTitle = document.title
  const { origin } = window.location
  const longState = "a".repeat(MAX_CONTEXT_URL_LENGTH + 1000)

  const setReferrer = (referrer: string): void => {
    vi.spyOn(document, "referrer", "get").mockReturnValue(referrer)
  }

  const buildViewReport = async (): Promise<MetricsEvent> => {
    const mm = getMetricsManager()
    await mm.initialize({ gatherUsageStats: true })
    return mm.buildEventProto("viewReport")
  }

  afterEach(() => {
    window.history.replaceState(null, "", originalHref)
    document.title = originalTitle
    vi.restoreAllMocks()
  })

  it("sends normal-sized values unchanged", async () => {
    window.history.replaceState(null, "", "/app/page")
    setReferrer("https://example.com/from")
    document.title = "My app"

    const event = await buildViewReport()

    expect(event.contextPageUrl).toBe(`${origin}/app/page`)
    expect(event.contextPageReferrer).toBe("https://example.com/from")
    expect(event.contextPageTitle).toBe("My app")
  })

  it("drops the query string and fragment from the page URL", async () => {
    window.history.replaceState(
      null,
      "",
      "/app/page?token=secret&userid=42&embed=true&embed_options=dark_theme#access_token=secret"
    )

    const event = await buildViewReport()

    expect(event.contextPageUrl).toBe(`${origin}/app/page`)
    expect(event.contextPagePath).toBe("/app/page")
  })

  it("omits the legacy contextPageSearch field", async () => {
    window.history.replaceState(null, "", "/app/page?embed=true&token=secret")

    const event = await buildViewReport()

    expect(event).not.toHaveProperty("contextPageSearch")
  })

  it.each([
    [`${origin}/other?token=secret#top`, `${origin}/other`],
    ["https://example.com/other?token=secret", "https://example.com/other"],
    [`${origin}/other?state=${longState}#top`, `${origin}/other`],
    [
      `https://example.com/other?state=${longState}`,
      "https://example.com/other",
    ],
  ])(
    "drops the query string and fragment from the referrer %#",
    async (referrer, expected) => {
      setReferrer(referrer)

      const event = await buildViewReport()

      expect(event.contextPageReferrer).toBe(expected)
    }
  )

  it("truncates a referrer that is still too long without its query string", async () => {
    setReferrer(`https://example.com/${longState}?x=1`)

    const event = await buildViewReport()

    expect(event.contextPageReferrer).toHaveLength(MAX_CONTEXT_URL_LENGTH)
    expect(event.contextPageReferrer).not.toContain("?x=1")
  })

  it("truncates a URL that is still too long without its query string", async () => {
    window.history.replaceState(null, "", `/app/${longState}?x=1#top`)

    const event = await buildViewReport()

    expect(event.contextPageUrl).toHaveLength(MAX_CONTEXT_URL_LENGTH)
    expect(event.contextPageUrl.startsWith(`${origin}/app/aaa`)).toBe(true)
    expect(event.contextPageUrl).not.toContain("?x=1")
    expect(event.contextPageUrl).not.toContain("#top")
  })

  it("truncates a long title", async () => {
    document.title = "t".repeat(MAX_CONTEXT_TITLE_LENGTH + 100)

    const event = await buildViewReport()

    expect(event.contextPageTitle).toBe("t".repeat(MAX_CONTEXT_TITLE_LENGTH))
  })

  it("bounds the context strings sent via postMessage", async () => {
    window.history.replaceState(null, "", `/app?state=${longState}`)
    document.title = "t".repeat(MAX_CONTEXT_TITLE_LENGTH + 100)
    const mm = getMetricsManager(undefined, "postMessage")
    await mm.initialize({ gatherUsageStats: true })

    mm.enqueue("viewReport")

    expect(mm.track).not.toHaveBeenCalled()
    expect(mm.postMessageEvent).toHaveBeenCalledTimes(1)
    const event = mm.postMessageEvent.mock.calls[0][1]
    expect(event.contextPageUrl).toBe(`${origin}/app`)
    expect(event.contextPageTitle).toHaveLength(MAX_CONTEXT_TITLE_LENGTH)
  })
})
