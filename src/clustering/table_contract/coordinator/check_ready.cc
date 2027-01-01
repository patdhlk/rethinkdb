// Copyright 2010-2015 RethinkDB, all rights reserved.
#include "clustering/table_contract/coordinator/check_ready.hpp"

#include <map>
#include <set>
#include <vector>

#include "clustering/table_contract/coordinator/calculate_misc.hpp"

bool check_all_replicas_ready(
        const raft_member_t<table_raft_state_t>::state_and_config_t &state_and_config,
        watchable_map_t<std::pair<server_id_t, contract_id_t>, contract_ack_t> *acks) {
    const table_raft_state_t &table_state = state_and_config.state;

    /* Check if the Raft configuration matches the contracts. `pump_configs()` changes it
    a while after the contracts, in two steps. Until the second step, a majority of the
    old members is needed to elect a leader. */
    std::set<server_id_t> remove_member_ids;
    std::map<server_id_t, raft_member_id_t> add_member_ids;
    raft_config_t final_config;
    calculate_member_ids_and_raft_config(
        state_and_config, &remove_member_ids, &add_member_ids, &final_config);
    if (state_and_config.config.is_joint_consensus() ||
            state_and_config.config.config != final_config) {
        return false;
    }

    for (const auto &pair : table_state.contracts) {

        /* Find the config shard corresponding to this contract */
        const table_config_t::shard_t *shard = nullptr;
        for (size_t i = 0; i < table_state.config.config.shards.size(); ++i) {
            if (table_state.config.shard_scheme.get_shard_range(i) ==
                    pair.second.first.inner) {
                shard = &table_state.config.config.shards[i];
                break;
            }
        }
        if (shard == nullptr) {
            return false;
        }

        /* Check if the config shard matches the contract */
        const contract_t &contract = pair.second.second;
        if (contract.replicas != shard->all_replicas ||
                contract.voters != shard->voting_replicas() ||
                static_cast<bool>(contract.temp_voters) ||
                !static_cast<bool>(contract.primary) ||
                contract.primary->server != shard->primary_replica ||
                static_cast<bool>(contract.primary->hand_over) ||
                contract.after_emergency_repair) {
            return false;
        }

        /* Check if all the replicas have acked the contract */
        for (const server_id_t &server : contract.replicas) {
            bool ok;
            acks->read_key(std::make_pair(server, pair.first),
            [&](const contract_ack_t *ack) {
                ok = (ack != nullptr) && (
                    ack->state == contract_ack_t::state_t::primary_ready ||
                        ack->state == contract_ack_t::state_t::secondary_streaming);
            });
            if (!ok) {
                return false;
            }
        }
    }
    return true;
}
