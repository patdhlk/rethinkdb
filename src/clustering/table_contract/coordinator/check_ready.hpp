// Copyright 2010-2015 RethinkDB, all rights reserved.
#ifndef CLUSTERING_TABLE_CONTRACT_COORDINATOR_HPP_
#define CLUSTERING_TABLE_CONTRACT_COORDINATOR_HPP_

#include "clustering/table_contract/contract_metadata.hpp"

/* Returns `true` if the contracts are consistent with the config, the acks indicate that
every server is executing its contracts and finished with all backfills, etc., and the
Raft configuration has caught up with the contracts. Until it has, the table can depend on
the servers that held it before, even if all the new replicas have the data. */
bool check_all_replicas_ready(
    const raft_member_t<table_raft_state_t>::state_and_config_t &state_and_config,
    watchable_map_t<std::pair<server_id_t, contract_id_t>, contract_ack_t> *acks);

#endif /* CLUSTERING_TABLE_CONTRACT_COORDINATOR_HPP_ */

