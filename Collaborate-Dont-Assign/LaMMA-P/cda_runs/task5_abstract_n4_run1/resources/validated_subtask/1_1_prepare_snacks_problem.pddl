(define (problem prepare_snacks_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    snacks - object
    counter - object
  )
  (:init
    (at robot1 counter)
    (at-location snacks counter)
    (not (inaction robot1))
  )
  (:goal
    (and
      (holding robot1 snacks)
    )
  )
)