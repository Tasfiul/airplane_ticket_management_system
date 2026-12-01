# Concurrent Redis Cache-Aside & Stream Write Benchmark Report

**Date:** 2026-12-01T03:14:20.933666+00:00  

**Target:** localhost:6432 (PgBouncer) & localhost:6379 (Redis)  

**Concurrency:** 100 Client Workers | 4 Stream Workers  


## 1. Executive Summary


- **Total Operations:** 10,000 (100.0% success, 0 errors)

- **Total Duration:** 7.83 seconds

- **Combined Throughput:** **1277.44 ops/sec**

- **Read Throughput:** 908.26 reads/sec

- **Write Throughput:** 369.18 writes/sec

- **Redis Cache Hit Ratio:** **84.46%**


## 2. Latency Metrics


| Workload Type | Count | Mean (ms) | p50 Median (ms) | p90 (ms) | p95 (ms) | p99 (ms) | Max (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Overall** | 10,000 | 75.38 | 33.37 | 169.22 | 215.86 | 531.44 | 980.29 |
| **Reads (Cache-Aside)** | 7,110 | 51.13 | 21.52 | 130.59 | 152.22 | 202.5 | 293.35 |
| **Writes (Redis Stream)** | 2,890 | 135.03 | 104.24 | 264.94 | 393.97 | 819.52 | 980.29 |

## 3. Per Operation Breakdown


| Operation | Category | Count | Success Rate | p50 (ms) | p95 (ms) | p99 (ms) | Cache Hit % |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `AUTH_LOGIN` | READ | 741 | 100.0% | 65.11 | 181.73 | 207.52 | 51.69% |
| `READ_AIRPORTS_CATALOG` | READ | 675 | 100.0% | 18.45 | 130.32 | 156.4 | 100.0% |
| `READ_CUSTOMER_BOOKINGS` | READ | 739 | 100.0% | 19.61 | 132.94 | 179.02 | 96.48% |
| `READ_CUSTOMER_BY_CITY` | READ | 720 | 100.0% | 19.03 | 136.24 | 203.81 | 100.0% |
| `READ_CUSTOMER_ME` | READ | 740 | 100.0% | 24.1 | 174.06 | 196.66 | 65.95% |
| `READ_CUSTOMER_PROFILE` | READ | 690 | 100.0% | 27.04 | 181.36 | 207.94 | 60.87% |
| `READ_FEATURED_ROUTES` | READ | 703 | 100.0% | 18.72 | 131.44 | 174.58 | 100.0% |
| `READ_FLIGHT_DETAILS` | READ | 662 | 100.0% | 19.17 | 134.38 | 204.66 | 97.28% |
| `READ_FLIGHT_SEATS` | READ | 698 | 100.0% | 41.89 | 157.26 | 246.65 | 97.13% |
| `READ_ROUTE_SEARCH` | READ | 742 | 100.0% | 21.42 | 174.14 | 201.4 | 78.3% |
| `WRITE_AUTH_REGISTER` | WRITE | 430 | 100.0% | 118.0 | 461.05 | 902.82 | N/A |
| `WRITE_BOOK_SEATS` | WRITE | 431 | 100.0% | 18.69 | 133.86 | 185.22 | N/A |
| `WRITE_CANCEL_BOOKING` | WRITE | 431 | 100.0% | 18.56 | 133.29 | 152.32 | N/A |
| `WRITE_CREATE_CUSTOMER` | WRITE | 401 | 100.0% | 121.28 | 531.41 | 849.57 | N/A |
| `WRITE_CREATE_FLIGHT` | WRITE | 391 | 100.0% | 140.64 | 553.38 | 886.72 | N/A |
| `WRITE_UPDATE_CUSTOMER` | WRITE | 401 | 100.0% | 128.89 | 512.68 | 836.48 | N/A |
| `WRITE_UPDATE_FLIGHT_STATUS` | WRITE | 405 | 100.0% | 127.32 | 548.79 | 799.71 | N/A |

## 4. Resource & Container Profiling


| Container / Process | Peak CPU (%) | Avg CPU (%) | Peak RAM (MB) | Avg RAM (MB) |
| :--- | :--- | :--- | :--- | :--- |
| `redis` | 42.35% | 29.6% | 21.95 MB | 21.13 MB |
| `pgbouncer` | 32.26% | 22.4% | 15.54 MB | 11.41 MB |
| `postgres` | 369.94% | 223.99% | 1220.61 MB | 1209.06 MB |
| Benchmark Client | 122.0% | 112.0% | 111.64 MB | 109.8 MB |

## 5. Redis State & Memory


- **Used Memory:** 7.86 MB (Peak: 508.21 MB)

- **Max Memory Limit:** 512.0 MB

- **Evicted Keys:** 0

- **Stream Length:** 2356
