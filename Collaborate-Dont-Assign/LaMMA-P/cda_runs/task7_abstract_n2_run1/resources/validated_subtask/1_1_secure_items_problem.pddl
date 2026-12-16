(define (problem secure_items_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    remoteControl - object
    cushion - object
    livingRoom - object
    safeLocation - object
  )
  (:init
    (at robot2 livingRoom)
    (at-location remoteControl livingRoom)
    (at-location cushion livingRoom)
    (inaction robot2)
  )
  (:goal
    (and
      (at-location remoteControl safeLocation)
      (at-location cushion safeLocation)
    )
  )
)